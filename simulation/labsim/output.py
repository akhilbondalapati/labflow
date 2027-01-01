"""Write a simulation to disk, with the records and the answer key in separate folders.

<out>/source/        what LabFlow ingests
<out>/ground_truth/  what evaluation code may read, and nothing else
"""

import csv
import hashlib
import io
import json
import shutil
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np

from labsim import __version__
from labsim.catalog import DEPARTMENTS, TESTS, instrument_id, laboratory_id
from labsim.episodes import DAY, Episode
from labsim.faults import FAULTS, NO_FAULT, OUTCOMES, Delivery, Row, apply_fault, plan_delivery
from labsim.randomness import stream
from labsim.simulate import INSTRUMENT_STATUSES, QC_STATUSES, STATUSES, Ints, Records, Simulation

FileFormat = Literal["csv", "jsonl"]
Partition = Literal["none", "day"]

COLUMNS = (
    "record_id", "sample_id", "laboratory_id", "department", "instrument_id", "test_category",
    "test_type", "collected_at", "arrived_at", "started_at", "completed_at", "result_value",
    "unit", "reference_low", "reference_high", "processing_status", "qc_status",
    "instrument_status", "reagent_batch_id",
)  # fmt: skip
NUMERIC_COLUMNS = frozenset({"result_value", "reference_low", "reference_high"})
LABEL_COLUMNS = ("file", "line", "record_id", "fault", "field", "expected_outcome", "episode_id")
EPISODE_COLUMNS = (
    "episode_id", "kind", "laboratory_id", "department", "instrument_id", "started_at",
    "ended_at", "ramp", "magnitude", "records_affected",
)  # fmt: skip
CHUNK = 20_000


class _HashedFile:
    """A text file that counts and hashes what is written to it."""

    def __init__(self, path: Path) -> None:
        self.name = path.name
        self.rows = 0
        self._digest = hashlib.sha256()
        self._file = path.open("wb")

    def write(self, line: str) -> None:
        data = (line + "\n").encode()
        self._digest.update(data)
        self._file.write(data)

    def close(self) -> None:
        self._file.close()

    def summary(self) -> dict[str, Any]:
        return {"name": self.name, "rows": self.rows, "sha256": self._digest.hexdigest()}


def _csv_line(values: list[str]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(values)
    return buffer.getvalue()


def _json_line(row: Row) -> str:
    def convert(name: str, value: str) -> str | float | None:
        if value == "":
            return None
        if name in NUMERIC_COLUMNS:
            try:
                return float(value)
            except ValueError:
                return value  # A damaged result stays the text it is.
        return value

    return json.dumps({name: convert(name, value) for name, value in row.items()})


def _truncate(line: str, file_format: FileFormat, rng: np.random.Generator) -> str:
    """Cut a line so that no parser can mistake it for a complete record."""
    if file_format == "jsonl":
        return line[: int(len(line) * rng.uniform(0.2, 0.9))]
    kept = int(rng.integers(3, len(COLUMNS) - 3))
    return ",".join(line.split(",")[:kept])


class _Formatter:
    """Turns simulated records into rows of text."""

    def __init__(self, simulation: Simulation) -> None:
        self._start = np.datetime64(simulation.config.start, "s")
        self._records = simulation.records
        self._first_id = simulation.config.first_id

    def timestamps(self, seconds: Ints) -> list[str]:
        text = np.datetime_as_string(self._start + seconds.astype("timedelta64[s]"), unit="s")
        return [f"{t}Z" if s >= 0 else "" for t, s in zip(text.tolist(), seconds, strict=True)]

    def rows(self, index: Ints) -> Iterator[tuple[int, Row]]:
        r: Records = self._records.take(index)
        times = zip(*map(self.timestamps, (r.collected, r.arrived, r.started, r.completed)),
                    strict=True)  # fmt: skip
        for i, (record, (collected, arrived, started, completed)) in enumerate(
            zip(index.tolist(), times, strict=True)
        ):
            test, laboratory = TESTS[r.test[i]], int(r.laboratory[i])
            department = DEPARTMENTS[r.department[i]]
            low, high = test.reference or ("", "")
            assigned = r.instrument[i] >= 0
            batch = f"RB-{laboratory_id(laboratory)[4:]}-{department.code}-{r.batch[i]:03d}"
            yield (
                int(r.test[i]),
                {
                    "record_id": f"REC-{self._first_id + record:09d}",
                    "sample_id": f"SMP-{self._first_id + r.sample[i]:09d}",
                    "laboratory_id": laboratory_id(laboratory),
                    "department": department.name,
                    "instrument_id": (
                        instrument_id(laboratory, department, int(r.instrument[i]))
                        if assigned
                        else ""
                    ),
                    "test_category": test.category,
                    "test_type": test.code,
                    "collected_at": collected,
                    "arrived_at": arrived,
                    "started_at": started,
                    "completed_at": completed,
                    "result_value": (
                        "" if np.isnan(r.value[i]) else f"{r.value[i]:.{test.decimals}f}"
                    ),
                    "unit": test.unit,
                    "reference_low": str(low),
                    "reference_high": str(high),
                    "processing_status": STATUSES[r.status[i]],
                    "qc_status": QC_STATUSES[r.qc[i]] if r.qc[i] >= 0 else "",
                    "instrument_status": (
                        INSTRUMENT_STATUSES[r.instrument_status[i]] if assigned else ""
                    ),
                    "reagent_batch_id": batch if assigned else "",
                },
            )


def _episode_row(episode: Episode, affected: int, formatter: _Formatter) -> list[str]:
    department = DEPARTMENTS[episode.department]
    started, ended = formatter.timestamps(np.array([episode.start, episode.end]))
    return [
        episode.id,
        episode.kind.value,
        laboratory_id(episode.laboratory),
        department.name,
        ""
        if episode.instrument is None
        else instrument_id(episode.laboratory, department, episode.instrument),
        started,
        ended,
        str(episode.ramp).lower(),
        str(episode.magnitude),
        str(affected),
    ]


def _write(
    simulation: Simulation, out: Path, file_format: FileFormat, partition: Partition
) -> dict[str, Any]:
    source, truth = out / "source", out / "ground_truth"
    source.mkdir(parents=True)
    truth.mkdir()
    config, episodes, records = simulation.config, simulation.episodes, simulation.records
    delivery: Delivery = plan_delivery(simulation)
    formatter = _Formatter(simulation)
    rng = stream(config.seed, "fault details")

    file_index = delivery.sent // DAY if partition == "day" else np.zeros(len(delivery), np.int64)
    counts = {"rows": len(delivery), "accept": 0, "reject": 0, "duplicate": 0}
    written: list[dict[str, Any]] = []

    with ExitStack() as stack:
        labels = _HashedFile(truth / "record_labels.csv")
        stack.callback(labels.close)
        labels.write(_csv_line(list(LABEL_COLUMNS)))

        for number in np.unique(file_index).tolist():
            day = config.start + timedelta(days=number)
            stem = f"records-{day}" if partition == "day" else "records"
            file = _HashedFile(source / f"{stem}.{file_format}")
            stack.callback(file.close)
            header = 1 if file_format == "csv" else 0
            if header:
                file.write(_csv_line(list(COLUMNS)))

            begin, end = np.searchsorted(file_index, [number, number + 1]).tolist()
            for lower in range(begin, end, CHUNK):
                part = slice(lower, min(lower + CHUNK, end))
                index = delivery.record[part]
                for (test, row), record, code in zip(
                    formatter.rows(index), index.tolist(), delivery.fault[part].tolist(),
                    strict=True,
                ):  # fmt: skip
                    record_id, fault, field = row["record_id"], "", ""
                    outcome = "accept"
                    if code != NO_FAULT:
                        fault = FAULTS[code]
                        outcome = OUTCOMES[fault].value
                        field = apply_fault(fault, row, test, rng)
                    line = _csv_line(list(row.values())) if header else _json_line(row)
                    if fault == "truncated_row":
                        line = _truncate(line, file_format, rng)
                    file.write(line)
                    file.rows += 1
                    counts[outcome] += 1
                    episode = int(records.episode[record])
                    if fault or episode >= 0:
                        labels.write(_csv_line([
                            file.name, str(file.rows + header), record_id, fault, field, outcome,
                            episodes[episode].id if episode >= 0 else "",
                        ]))  # fmt: skip
                        labels.rows += 1
            file.close()
            written.append(file.summary())

        events = _HashedFile(truth / "episodes.csv")
        stack.callback(events.close)
        events.write(_csv_line(list(EPISODE_COLUMNS)))
        affected = np.bincount(records.episode[records.episode >= 0], minlength=len(episodes))
        for index_, episode_ in enumerate(episodes):
            events.write(_csv_line(_episode_row(episode_, int(affected[index_]), formatter)))
            events.rows += 1

    # The manifest reveals which anomalies were requested, so it belongs to the answer key.
    manifest = {
        "generator_version": __version__,
        "numpy_version": np.__version__,
        "config": config.model_dump(mode="json"),
        "expected": counts,
        "source_files": written,
        "ground_truth_files": [labels.summary(), events.summary()],
    }
    (truth / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def write_simulation(
    simulation: Simulation,
    out: Path,
    file_format: FileFormat = "csv",
    partition: Partition = "none",
    replace: bool = False,
) -> dict[str, Any]:
    """Write everything to a temporary folder and move it into place once complete."""
    if out.exists():
        if not replace:
            raise FileExistsError(f"{out} already exists. Use --force to replace it.")
        if not (out / "ground_truth" / "manifest.json").is_file():
            raise FileExistsError(f"{out} was not created by this generator, so it is kept.")
    partial = out.with_name(out.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    try:
        manifest = _write(simulation, partial, file_format, partition)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    if out.exists():
        shutil.rmtree(out)
    partial.rename(out)
    return manifest
