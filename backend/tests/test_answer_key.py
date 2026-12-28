"""The pipeline against the simulator's answer key, row by row.

The simulator runs as a separate program. The backend cannot import it, and the pipeline is
given only its source folder. See docs/adr/0004-separate-simulator.md.
"""

import csv
import json
import os
import subprocess
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from tests.conftest import IngestionDatabase

pytestmark = pytest.mark.integration

SIMULATION = Path(__file__).parents[2] / "simulation"
REASONS = {
    "duplicate_conflicting": "conflicting_duplicate",
    "missing_field": "missing_field",
    "invalid_timestamp": "invalid_timestamp",
    "event_order": "event_order",
    "impossible_duration": "impossible_duration",
    "unknown_unit": "unknown_unit",
    "non_numeric_result": "invalid_number",
    "truncated_row": "malformed_row",
}


@pytest.fixture
def db(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


def simulate(out: Path, *options: str) -> Path:
    command = ["uv", "run", "--locked", "python", "-m", "labsim", "--out", str(out), *options]
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    subprocess.run(command, cwd=SIMULATION, env=environment, check=True, capture_output=True)  # noqa: S603
    return out


def as_json_arrays(source: Path) -> None:
    """The simulator does not write arrays. A cut-off record would break a whole array, so an
    element that is not a record takes its place."""
    for path in list(source.iterdir()):
        lines = path.read_text().splitlines()
        elements = [line if line.endswith("}") else '"cut off"' for line in lines]
        path.with_suffix(".json").write_text(f"[{','.join(elements)}]")
        path.unlink()


@pytest.mark.parametrize(
    ("file_format", "options"),
    [
        ("csv", ["--days", "30", "--laboratories", "2", "--seed", "7"]),
        ("jsonl", ["--days", "8", "--laboratories", "3", "--partition", "day"]),
        ("json", ["--days", "15", "--laboratories", "1", "--seed", "11"]),
    ],
)
def test_the_pipeline_agrees_with_every_label(
    db: Engine, tmp_path: Path, file_format: str, options: list[str]
) -> None:
    written = "csv" if file_format == "csv" else "jsonl"
    out = simulate(tmp_path / "data", "--format", written, *options)
    if file_format == "json":
        as_json_arrays(out / "source")
    runs = list(ingest(db, [out / "source"], batch_size=1_000))

    expected = json.loads((out / "ground_truth" / "manifest.json").read_text())["expected"]
    assert expected["reject"] > 50
    assert expected["duplicate"] > 10
    totals = [sum(getattr(run, name) for run in runs) for name in
              ("received", "accepted", "rejected", "duplicates")]  # fmt: skip
    assert totals == [expected[name] for name in ("rows", "accept", "reject", "duplicate")]

    with (out / "ground_truth" / "record_labels.csv").open() as file:
        labels = {
            (Path(label["file"]).stem, int(label["line"])): REASONS[label["fault"]]
            for label in csv.DictReader(file)
            if label["expected_outcome"] == "reject"
        }
    with db.connect() as connection:
        rejected = connection.execute(
            text("""SELECT source_name, source_line, reason, errors FROM rejected_records
                    JOIN ingestion_runs i ON i.id = ingestion_run_id""")
        ).all()
        results = connection.scalar(text("SELECT count(*) FROM test_results"))
    assert {(Path(r.source_name).stem, r.source_line): r.reason for r in rejected} == labels
    # A record has at most one fault, so a second reason would be a false accusation.
    assert Counter(len(r.errors) for r in rejected) == {1: expected["reject"]}
    assert results == expected["accept"]
