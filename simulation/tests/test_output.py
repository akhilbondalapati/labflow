"""Written files: every fault is real, every label is right, and no label leaks."""

import csv
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from labsim.__main__ import main
from labsim.catalog import TESTS
from labsim.config import load_config
from labsim.episodes import Kind
from labsim.faults import BAD_TIMESTAMPS, FAULTS, OUTCOMES, REQUIRED_FIELDS, TIME_FIELDS
from labsim.output import COLUMNS, write_simulation
from labsim.simulate import Simulation, simulate
from tests.conftest import CONFIGS, only

BY_CODE = {t.code: t for t in TESTS}


@dataclass(frozen=True)
class Output:
    path: Path
    simulation: Simulation
    manifest: dict[str, Any]

    def labels(self) -> dict[int, dict[str, str]]:
        """Labels by line number, for output with a single source file."""
        with (self.path / "ground_truth" / "record_labels.csv").open() as file:
            return {int(row["line"]): row for row in csv.DictReader(file)}

    def lines(self) -> Iterator[tuple[int, str]]:
        """Records with their line numbers, without the CSV header."""
        (source,) = (self.path / "source").iterdir()
        for number, line in enumerate(source.read_text().splitlines(), start=1):
            if source.suffix == ".jsonl" or number > 1:
                yield number, line


@pytest.fixture(scope="session", params=["csv", "jsonl"])
def output(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Output:
    """Three months with extra faults, so that each kind occurs often enough to check."""
    config = load_config(None, days=90, laboratories=2, seed=7, faults={"prevalence": 2.0})
    simulation = simulate(config)
    path = tmp_path_factory.mktemp("output") / request.param
    manifest = write_simulation(simulation, path, request.param)
    assert manifest == json.loads((path / "ground_truth" / "manifest.json").read_text())
    return Output(path, simulation, manifest)


def parse(line: str, output: Output) -> dict[str, str] | None:
    """Read one line as its file format, or return None if it is structurally broken."""
    if output.path.name == "csv":
        values = next(csv.reader([line]))
        return dict(zip(COLUMNS, values, strict=True)) if len(values) == len(COLUMNS) else None
    try:
        row = json.loads(line)
    except json.JSONDecodeError:
        return None
    return {name: "" if value is None else str(value) for name, value in row.items()}


def verdict(row: dict[str, str] | None, seen: dict[str, tuple[object, ...]]) -> str:
    """A small validator written from the rules in docs/SIMULATION.md.

    It shares no logic with the generator. If it agrees with the labels on every row, the
    labels are right and each fault can be found from the data alone.
    """
    if row is None:
        return "reject"
    status = row["processing_status"]
    required = {"record_id", "sample_id", "laboratory_id", "test_type", "unit", "collected_at"}
    required |= {"arrived_at"}
    if status != "queued":
        required |= {"instrument_id", "started_at", "reagent_batch_id"}
    if status in ("completed", "failed"):
        required |= {"completed_at"}
    if status == "completed":
        required |= {"result_value", "qc_status"}
    if any(not row[name] for name in required):
        return "reject"
    try:
        times = [datetime.fromisoformat(row[name]) for name in TIME_FIELDS if row[name]]
        value = float(row["result_value"]) if row["result_value"] else None
    except ValueError:
        return "reject"
    if times != sorted(times):
        return "reject"
    if len(times) == 4 and times[3] - times[2] > timedelta(days=1):
        return "reject"
    test = BY_CODE[row["test_type"]]
    if row["unit"] != test.unit and row["unit"] not in test.alternatives:
        return "reject"
    content = (row["sample_id"], row["unit"], value, *times)
    earlier = seen.setdefault(row["record_id"], content)
    if earlier is content:
        return "accept"
    return "duplicate" if earlier == content else "reject"


def test_an_independent_validator_agrees_with_every_label(output: Output) -> None:
    labels = output.labels()
    seen: dict[str, tuple[object, ...]] = {}
    counts: Counter[str] = Counter()
    for number, line in output.lines():
        expected = labels[number]["expected_outcome"] if number in labels else "accept"
        assert verdict(parse(line, output), seen) == expected, (number, line, labels.get(number))
        counts[expected] += 1
    expected_counts = {k: v for k, v in output.manifest["expected"].items() if k != "rows"}
    assert counts == expected_counts
    assert counts.total() == output.manifest["expected"]["rows"]


def test_every_fault_occurs_at_about_its_configured_rate(output: Output) -> None:
    faults = Counter(label["fault"] for label in output.labels().values() if label["fault"])
    assert set(faults) == set(FAULTS)
    completed = int((output.simulation.records.status == 0).sum())
    rates = output.simulation.config.faults.rates()
    # Surges add to some kinds, and not every test has another unit, so those are skipped.
    for name in ("duplicate_exact", "event_order", "impossible_duration", "offset_timestamp"):
        assert faults[name] / completed == pytest.approx(rates[name], rel=0.25)


def test_labels_name_the_record_even_when_its_identifier_is_damaged(output: Output) -> None:
    lines = dict(output.lines())
    blanked = [n for n, label in output.labels().items() if label["field"] == "record_id"]
    assert blanked
    for number in blanked:
        row = parse(lines[number], output)
        assert row is not None
        assert row["record_id"] == ""
        assert output.labels()[number]["record_id"].startswith("REC-")


def test_alternative_units_convert_back(output: Output) -> None:
    lines = dict(output.lines())
    records = output.simulation.records
    checked = 0
    for number, label in output.labels().items():
        if label["fault"] == "alternative_unit":
            row = parse(lines[number], output)
            assert row is not None
            test = BY_CODE[row["test_type"]]
            original = records.value[int(label["record_id"][4:]) - 1]
            converted = float(row["result_value"]) / test.alternatives[row["unit"]]
            assert converted == pytest.approx(original, abs=0.6 * 10**-test.decimals)
            checked += 1
    assert checked > 100


def test_bad_timestamps_really_cannot_be_parsed() -> None:
    for text in BAD_TIMESTAMPS:
        with pytest.raises(ValueError, match=r"."):
            datetime.fromisoformat(text)
    assert set(REQUIRED_FIELDS) <= set(COLUMNS)


def test_surges_raise_the_rejection_rate(tmp_path: Path) -> None:
    config = load_config(None, days=90, faults={"missing_field": 0.001})
    simulation = simulate(config)
    write_simulation(simulation, tmp_path / "s")
    labels = Output(tmp_path / "s", simulation, {}).labels().values()
    surges = {e.id: e for e in simulation.episodes if e.kind is Kind.REJECTION_SURGE}
    affected = np.bincount(simulation.records.episode[simulation.records.episode >= 0])
    index = {e.id: i for i, e in enumerate(simulation.episodes)}
    expected = sum(affected[index[i]] * e.magnitude for i, e in surges.items())
    rejected = sum(
        label["episode_id"] in surges and label["expected_outcome"] == "reject" for label in labels
    )
    assert rejected == pytest.approx(expected, rel=0.25)


# Leakage


def test_source_folder_reveals_nothing_about_the_labels(output: Output) -> None:
    source = output.path / "source"
    assert [p.stem for p in source.iterdir()] == ["records"]
    text = next(source.iterdir()).read_text()
    words = [k.value for k in Kind] + list(FAULTS) + [*OUTCOMES.values(), "EP-", "episode", "fault"]
    assert [w for w in words if w in text] == []
    first = parse(next(output.lines())[1], output)
    assert first is not None
    assert tuple(first) == COLUMNS


def test_identifiers_do_not_reveal_samples_added_by_a_spike() -> None:
    r = simulate(only("workload_spike")).records
    assert np.all(np.diff(r.collected) >= 0)
    _, first = np.unique(r.sample, return_index=True)
    assert np.all(np.diff(first) > 0)


# Reproducibility

GOLDEN = "4489568768174205f16b1a46001b6b4663884b7d7ca0f5f7889e6974f5b70969"


def run_cli(out: Path, hash_seed: str, *extra: str) -> None:
    command = [sys.executable, "-m", "labsim", "--out", str(out), "--days", "30", *extra]
    environment = os.environ | {"PYTHONHASHSEED": hash_seed}
    subprocess.run(command, check=True, env=environment, capture_output=True)  # noqa: S603


def contents(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_the_same_seed_gives_identical_files_in_separate_processes(tmp_path: Path) -> None:
    run_cli(tmp_path / "a", "1")
    run_cli(tmp_path / "b", "2")
    run_cli(tmp_path / "c", "1", "--seed", "43")
    a, b, c = (contents(tmp_path / name) for name in "abc")
    assert a == b
    assert a["source/records.csv"] != c["source/records.csv"]


def test_another_first_id_changes_only_the_numbers(tmp_path: Path) -> None:
    """Two runs can be loaded into one database only if their records have different numbers."""

    def rows(name: str, first_id: int = 1) -> list[dict[str, str]]:
        config = only(days=2, laboratories=1, first_id=first_id)
        write_simulation(simulate(config), tmp_path / name)
        with (tmp_path / name / "source" / "records.csv").open() as file:
            return list(csv.DictReader(file))

    usual, moved = rows("usual"), rows("moved", first_id=1_000_001)
    assert usual[0]["record_id"] == "REC-000000001"
    for before, after in zip(usual, moved, strict=True):
        for column in ("record_id", "sample_id"):
            name, number = before[column].split("-")
            assert after[column] == f"{name}-{int(number) + 1_000_000:09d}"
            before[column] = after[column]
        assert before == after


def test_output_matches_the_recorded_checksum(tmp_path: Path) -> None:
    """Fails when the generated data changes, on purpose or not, on any platform.

    If the change is intended, update GOLDEN and say so in the commit, because benchmark and
    model results from before the change are no longer comparable.
    """
    config = load_config(None, days=30, laboratories=1)
    manifest = write_simulation(simulate(config), tmp_path / "golden")
    assert manifest["source_files"][0]["sha256"] == GOLDEN


# Files and command line


def test_daily_files_hold_the_same_rows_in_the_same_order(tmp_path: Path) -> None:
    simulation = simulate(load_config(None, days=20, laboratories=1))
    whole = write_simulation(simulation, tmp_path / "whole")
    daily = write_simulation(simulation, tmp_path / "daily", partition="day")
    files = sorted((tmp_path / "daily" / "source").iterdir())
    assert [f.name for f in files][:2] == ["records-2026-01-01.csv", "records-2026-01-02.csv"]
    assert len(files) == 20
    joined = [line for f in files for line in f.read_text().splitlines()[1:]]
    assert joined == (tmp_path / "whole/source/records.csv").read_text().splitlines()[1:]
    assert daily["expected"] == whole["expected"]
    for entry in daily["source_files"]:
        data = (tmp_path / "daily" / "source" / entry["name"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry["sha256"]
        assert data.count(b"\n") == entry["rows"] + 1


def test_clean_configuration_has_no_labels(tmp_path: Path) -> None:
    config = load_config(CONFIGS / "clean.toml", days=10)
    manifest = write_simulation(simulate(config), tmp_path / "clean")
    assert manifest["expected"]["accept"] == manifest["expected"]["rows"] > 0
    assert [f["rows"] for f in manifest["ground_truth_files"]] == [0, 0]


def test_cli_replaces_only_its_own_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    arguments = ["--out", str(out), "--days", "5", "--laboratories", "1"]
    assert main(arguments) == 0
    assert "A correct pipeline accepts" in capsys.readouterr().out
    assert main(arguments) == 2
    assert "already exists" in capsys.readouterr().err
    assert main([*arguments, "--force"]) == 0

    precious = tmp_path / "precious"
    precious.mkdir()
    (precious / "thesis.txt").write_text("keep me")
    assert main(["--out", str(precious), "--days", "5", "--force"]) == 2
    assert (precious / "thesis.txt").read_text() == "keep me"


def test_a_failed_write_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> str:
        raise OSError("disk full")

    monkeypatch.setattr("labsim.output.apply_fault", fail)
    assert main(["--out", str(tmp_path / "out"), "--days", "20"]) == 2
    assert list(tmp_path.iterdir()) == []


def test_cli_reports_invalid_parameters(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--out", str(tmp_path / "x"), "--days", "0"]) == 2
    assert "days" in capsys.readouterr().err
