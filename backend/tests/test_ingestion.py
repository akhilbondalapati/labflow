"""The pipeline against PostgreSQL, connected with the same restricted role as in production."""

import json
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError

from app.ingestion import loading, pipeline
from app.ingestion.__main__ import main
from app.ingestion.catalog import (
    DEFAULT_CATALOG,
    CatalogError,
    CatalogFile,
    load_catalog,
    read_catalog,
    store_catalog,
)
from app.ingestion.pipeline import INGESTION_LOCK, IngestionBusyError, RunSummary, ingest
from app.ingestion.sources import SourceError
from tests.conftest import IngestionDatabase
from tests.test_validation import row

pytestmark = pytest.mark.integration


@pytest.fixture
def db(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    """The pipeline's engine, with the catalog loaded and no other rows."""
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


@pytest.fixture
def owner(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    engine = create_engine(ingestion_db.owner_url)
    yield engine
    engine.dispose()


def write(path: Path, rows: Sequence[dict[str, str] | str]) -> Path:
    path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows))
    return path


def load(
    db: Engine, path: Path, rows: Sequence[dict[str, str] | str], **options: Any
) -> RunSummary:
    (summary,) = ingest(db, [write(path, rows)], **options)
    return summary


def counts(summary: RunSummary) -> tuple[int, int, int, int]:
    return summary.received, summary.accepted, summary.rejected, summary.duplicates


def query(db: Engine, sql: str) -> list[tuple[Any, ...]]:
    with db.connect() as connection:
        return [tuple(r) for r in connection.execute(text(sql))]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    return tmp_path / "rows.jsonl"


def test_a_run_accounts_for_every_row(db: Engine, source: Path) -> None:
    good, other = row(), row(record_id="REC-2", result_value="5.0", unit="mmol/L")
    summary = load(db, source, [good, other, good, row(record_id="REC-3", unit="??"), "{broken"])
    assert counts(summary) == (5, 2, 2, 1)
    assert summary.reasons == {"unknown_unit": 1, "malformed_row": 1}
    runs = "SELECT status, received, accepted, rejected, duplicates, last_line, error"
    assert query(db, f"{runs} FROM ingestion_runs") == [("succeeded", 5, 2, 2, 1, 5, None)]
    stored = query(db, "SELECT source_record_id, value, converted_from FROM test_results")
    assert stored == [("REC-1", 92.0, None), ("REC-2", pytest.approx(90.08), "mmol/L")]
    assert query(db, "SELECT count(*) FROM samples") == [(1,)]


def test_a_rejected_row_keeps_its_reasons_position_and_text(db: Engine, source: Path) -> None:
    bad = row(unit="??", result_value="ERR")
    load(db, source, [row(), bad, "\\u0000 {"])
    rejected = query(
        db,
        """SELECT source_line, reason, errors, raw, l.code, d.name, occurred_at IS NOT NULL
           FROM rejected_records r LEFT JOIN laboratories l ON l.id = laboratory_id
           LEFT JOIN departments d ON d.id = department_id ORDER BY 1""",
    )
    errors = [
        {"code": "invalid_number", "field": "result_value"},
        {"code": "unknown_unit", "field": "unit"},
    ]
    assert rejected == [
        (2, "invalid_number", errors, json.dumps(bad), "LAB-01", "clinical chemistry", True),
        (3, "malformed_row", [{"code": "malformed_row"}], "\\u0000 {", None, None, False),
    ]


def test_unknown_codes_never_extend_the_catalog(db: Engine, source: Path) -> None:
    summary = load(db, source, [row(instrument_id="LAB-01-CHE-1"), row(laboratory_id="LAB-99")])
    assert summary.reasons == {"unknown_instrument": 1, "unknown_laboratory": 1}
    assert query(db, "SELECT count(*) FROM instruments") == [(24,)]
    assert query(db, "SELECT count(*) FROM reagent_batches") == [(0,)]


# Duplicates. Each case runs within one batch, and again with a batch per row, where the
# earlier row comes from the database.

QUEUED, STARTED, DONE, FAILED = (
    row(status) for status in ("queued", "in_progress", "completed", "failed")
)
NEXT = {"record_id": "REC-2"}
CASES: dict[str, tuple[list[dict[str, str]], tuple[int, int, int, int], str | None]] = {
    "same row": ([DONE, DONE], (2, 1, 0, 1), None),
    "same row in another time zone": (
        [DONE, row(arrived_at="2026-03-02T09:00:00+01:00")], (2, 1, 0, 1), None),
    "different result": ([DONE, row(result_value="93")], (2, 1, 1, 0), "conflicting_duplicate"),
    "different sample": ([DONE, row(sample_id="SMP-2")], (2, 1, 1, 0), "conflicting_duplicate"),
    "progress": ([QUEUED, STARTED, DONE], (3, 3, 0, 0), None),
    "progress to failure": ([STARTED, FAILED], (2, 2, 0, 0), None),
    "old snapshot": ([DONE, STARTED, QUEUED], (3, 1, 0, 2), None),
    "ended twice": ([FAILED, DONE], (2, 1, 1, 0), "conflicting_duplicate"),
    "progress on another instrument": (
        [STARTED, row(instrument_id="LAB-01-CHE-02")], (2, 1, 1, 0), "conflicting_duplicate"),
    "corrected after rejection": ([row(unit="??"), DONE], (2, 1, 1, 0), "unknown_unit"),
    "second test of a sample": ([DONE, row(**NEXT)], (2, 2, 0, 0), None),
    "sample collected at two times": (
        [DONE, row(**NEXT, collected_at="2026-03-02T07:31:00Z")], (2, 1, 1, 0), "sample_conflict"),
    "sample in two laboratories": (
        [DONE, row(**NEXT, laboratory_id="LAB-02", instrument_id="LAB-02-CHE-01",
                   reagent_batch_id="RB-2")], (2, 1, 1, 0), "sample_conflict"),
    "reagent batch of another department": (
        [DONE, row(**NEXT, sample_id="SMP-2", department="hematology", test_type="HGB",
                   unit="g/dL", instrument_id="LAB-01-HEM-01")], (2, 1, 1, 0), "wrong_location"),
}  # fmt: skip


@pytest.mark.parametrize("batch_size", [100, 1])
@pytest.mark.parametrize("case", CASES)
def test_repeated_records(db: Engine, source: Path, case: str, batch_size: int) -> None:
    rows, expected, reason = CASES[case]
    summary = load(db, source, rows, batch_size=batch_size)
    assert counts(summary) == expected
    assert list(summary.reasons) == ([reason] if reason else [])


@pytest.mark.parametrize("batch_size", [100, 1])
def test_progress_ends_with_the_final_state(db: Engine, source: Path, batch_size: int) -> None:
    load(db, source, [QUEUED, STARTED, DONE, QUEUED], batch_size=batch_size)
    columns = "SELECT status, value, qc_status, i.code, b.code FROM test_results r"
    joins = "JOIN instruments i ON i.id = instrument_id JOIN reagent_batches b"
    assert query(db, f"{columns} {joins} ON b.id = reagent_batch_id") == [
        ("completed", 92.0, "pass", "LAB-01-CHE-01", "RB-1")
    ]


# Files and runs


def test_a_folder_is_ingested_incrementally(db: Engine, tmp_path: Path) -> None:
    write(tmp_path / "2026-03-02.jsonl", [QUEUED])
    write(tmp_path / ".hidden", ["not a source file"])
    assert [counts(run) for run in ingest(db, [tmp_path])] == [(1, 1, 0, 0)]
    write(tmp_path / "2026-03-03.jsonl", [DONE, row(**NEXT)])
    first, second = ingest(db, [tmp_path])
    assert first.skipped
    assert counts(second) == (2, 2, 0, 0)
    assert query(db, "SELECT count(*) FROM test_results") == [(2,)]


def test_small_batches_do_not_read_whole_tables(db: Engine, owner: Engine, tmp_path: Path) -> None:
    """Statistics made while the tables are nearly empty used to slow down everything after."""

    def rows(numbers: range) -> list[dict[str, str]]:
        return [row(record_id=f"REC-{n}", sample_id=f"S-{n}") for n in numbers]

    def tables() -> tuple[int, int]:
        ((inserted, read),) = query(
            owner,
            "SELECT sum(n_tup_ins), sum(seq_tup_read) FROM pg_stat_user_tables"
            " WHERE relname IN ('samples', 'test_results')",
        )
        return int(inserted), int(read)

    load(db, tmp_path / "first.jsonl", rows(range(20)))
    with owner.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("VACUUM ANALYZE samples, test_results"))
    inserted, read = tables()
    load(db, tmp_path / "second.jsonl", rows(range(20, 1020)), batch_size=50)
    # The counters arrive when the ingestion's connection has ended.
    deadline = time.monotonic() + 10
    while tables()[0] < inserted + 2000 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert tables()[0] == inserted + 2000
    assert tables()[1] - read < 1000


def test_ingesting_a_file_again_adds_nothing(db: Engine, source: Path) -> None:
    rows = [DONE, row(**NEXT), row(record_id="REC-3", unit="??")]
    assert counts(load(db, source, rows)) == (3, 2, 1, 0)
    results = query(db, "SELECT * FROM test_results ORDER BY id")
    assert counts(load(db, source, rows, again=True)) == (3, 0, 1, 2)
    assert query(db, "SELECT * FROM test_results ORDER BY id") == results


def test_a_broken_file_keeps_complete_batches_and_does_not_stop_others(
    db: Engine, tmp_path: Path
) -> None:
    path = tmp_path / "1.json"
    path.write_text(f"[{json.dumps(DONE)}, {json.dumps(row(**NEXT))}, {{")
    write(tmp_path / "2.jsonl", [row(record_id="REC-3")])
    message = "record 3 is not valid JSON, or is too long"
    for attempt in (1, 2):
        broken, other = ingest(db, [tmp_path], batch_size=1)
        assert (broken.error, counts(broken)) == (message, (2, 2, 0, 0))
        assert other.skipped == (attempt == 2)
        columns = "SELECT status, received, accepted, last_line, error, attempts"
        runs = query(db, f"{columns} FROM ingestion_runs WHERE source_name = '1.json'")
        assert runs == [("failed", 2, 2, 2, message, attempt)]
    # The repaired file is another file, so it starts from its first record.
    path.write_text(json.dumps([DONE, row(**NEXT)]))
    (repaired,) = ingest(db, [path])
    assert (repaired.resumed_after, counts(repaired)) == (None, (2, 0, 0, 2))


def test_a_file_read_as_the_wrong_format_starts_over(db: Engine, source: Path) -> None:
    """Its line numbers mean something else then, so continuing after one would lose rows."""
    lines = write(source, [json.dumps([DONE]), json.dumps([DONE])])
    array = source.with_suffix(".json")
    array.write_bytes(lines.read_bytes())
    assert [run.error for run in ingest(db, [array], batch_size=1)] == [
        "there is more text after the JSON array"
    ]
    (summary,) = ingest(db, [lines])
    assert (summary.resumed_after, counts(summary)) == (None, (2, 0, 2, 0))


def test_a_database_error_rolls_back_its_whole_batch(
    db: Engine, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If a bug let a bad row through, the constraint stops it and nothing is half stored."""
    store = loading.store_records

    def broken(connection: Any, run_id: int, records: Any, stored: Any) -> None:
        store(connection, run_id, records, stored)
        if "REC-2" in {record.record_id for record in records}:
            connection.execute(text("UPDATE test_results SET value = 'NaN'"))

    monkeypatch.setattr(loading, "store_records", broken)
    rows = [DONE, row(record_id="REC-9", unit="??"), row(**NEXT), row(record_id="REC-3", unit="?")]
    with pytest.raises(IntegrityError):
        load(db, source, rows, batch_size=2)
    columns = "SELECT status, received, accepted, rejected, last_line, error FROM ingestion_runs"
    assert query(db, columns) == [("failed", 2, 1, 1, 2, CheckViolation.__name__)]
    assert query(db, "SELECT source_record_id FROM test_results") == [("REC-1",)]
    assert query(db, "SELECT source_line FROM rejected_records") == [(2,)]

    # Once the cause is fixed, the same call continues the run.
    monkeypatch.undo()
    (summary,) = ingest(db, [source])
    assert (summary.resumed_after, counts(summary)) == (2, (4, 2, 2, 0))
    assert summary.reasons == {"unknown_unit": 2}
    attempts = "SELECT status, attempts, error, active_seconds > 0 FROM ingestion_runs"
    assert query(db, attempts) == [("succeeded", 2, None, True)]


def test_rows_are_never_stored_without_the_position_to_continue_from(
    db: Engine, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise RuntimeError

    monkeypatch.setattr(pipeline, "_save_progress", broken)
    with pytest.raises(RuntimeError):
        load(db, source, [DONE, row(**NEXT, unit="??")])
    assert query(db, "SELECT last_line, error FROM ingestion_runs") == [(0, "RuntimeError")]
    for table in ("samples", "test_results", "rejected_records"):
        assert query(db, f"SELECT count(*) FROM {table}") == [(0,)]  # noqa: S608


def test_only_one_ingestion_runs_at_a_time(db: Engine, source: Path) -> None:
    write(source, [DONE])
    with db.connect() as other:
        other.execute(text(f"SELECT pg_advisory_lock({INGESTION_LOCK})"))
        with pytest.raises(IngestionBusyError):
            list(ingest(db, [source]))
        other.execute(text("SELECT pg_advisory_unlock_all()"))
    assert len(list(ingest(db, [source]))) == 1
    assert len(list(ingest(db, [source], again=True))) == 1  # The lock was released.


def test_unusable_paths_are_refused_before_anything_is_loaded(db: Engine, tmp_path: Path) -> None:
    write(tmp_path / "a.jsonl", [DONE])
    write(tmp_path / "notes.txt", ["hello"])
    (tmp_path / "empty").mkdir()
    for path, message in (
        (tmp_path, "notes.txt"), (tmp_path / "empty", "no files"), (tmp_path / "b", "not exist"),
    ):  # fmt: skip
        with pytest.raises(SourceError, match=message):
            list(ingest(db, [path]))
    assert query(db, "SELECT count(*) FROM ingestion_runs") == [(0,)]


# Catalog


def test_loading_the_catalog_again_changes_nothing(db: Engine) -> None:
    names = ("laboratories", "departments", "instruments", "test_definitions", "unit_conversions")
    tables = [f"SELECT * FROM {name} ORDER BY 1, 2" for name in names]  # noqa: S608
    before = [query(db, table) for table in tables]
    with db.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    assert [query(db, table) for table in tables] == before


CHANGES: dict[str, tuple[str, str]] = {
    'unit = "g/dL"': ('unit = "kg/L"', "HGB: unit"),
    '"g/L" = 0.1': ('"g/L" = 0.2', "HGB: the factor for g/L"),
    'hematology = ["LAB-01-HEM-01", "LAB-01-HEM-02"]': (
        'hematology = ["LAB-01-HEM-01"]\nimmunology = ["LAB-01-HEM-02"]',
        "LAB-01-HEM-02: department_id",
    ),
}


@pytest.mark.parametrize("old", CHANGES)
def test_the_meaning_of_stored_results_cannot_change(db: Engine, tmp_path: Path, old: str) -> None:
    new, message = CHANGES[old]
    content = DEFAULT_CATALOG.read_text()
    if "immunology" in new:  # The key may appear only once in a table.
        content = content.replace('immunology = ["LAB-01-IMM-01", "LAB-01-IMM-02"]\n', "")
    assert old in content
    path = tmp_path / "catalog.toml"
    path.write_text(content.replace(old, new, 1))
    with pytest.raises(CatalogError, match=message), db.begin() as connection:
        store_catalog(connection, read_catalog(path))


def test_descriptions_can_be_corrected(db: Engine, tmp_path: Path) -> None:
    path = tmp_path / "catalog.toml"
    path.write_text(DEFAULT_CATALOG.read_text().replace("[12.0, 17.0]", "[12.5, 17.5]"))
    with db.begin() as connection:
        store_catalog(connection, read_catalog(path))
    ranges = "SELECT reference_low, reference_high FROM test_definitions WHERE code = 'HGB'"
    assert query(db, ranges) == [(12.5, 17.5)]


TEST = {"code": "T", "department": "d", "category": "c", "unit": "u"}


@pytest.mark.parametrize(
    ("tests", "laboratories", "message"),
    [
        ([TEST | {"reference_range": [2, 1]}], {"L": {}}, "reversed"),
        ([TEST | {"conversions": {"u": 1}}], {"L": {}}, "into itself"),
        ([TEST | {"conversions": {"v": 0}}], {"L": {}}, "greater than 0"),
        ([TEST | {"colour": "red"}], {"L": {}}, "Extra inputs"),
        ([TEST, TEST], {"L": {}}, "test codes appear more than once"),
        ([TEST], {"L": {"d": ["I", "I"]}}, "instrument codes appear more than once"),
        ([TEST], {"L": {"x": ["I"]}}, "no tests are defined"),
        ([TEST], {}, "at least 1"),
    ],
)
def test_a_contradictory_catalog_is_refused(
    tests: list[dict[str, Any]], laboratories: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        CatalogFile.model_validate({"tests": tests, "laboratories": laboratories})


# Command line


def test_command_line(
    db: Engine,
    owner: Engine,
    ingestion_db: IngestionDatabase,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LABFLOW_DATABASE_URL", ingestion_db.api_url)
    write(source, [DONE, row(**NEXT, unit="??")])
    ingestion_db.clear()

    assert main(["files", str(source)]) == 1
    assert "the catalog is empty" in capsys.readouterr().err
    assert main(["catalog"]) == 0
    assert "17 tests and 3 laboratories" in capsys.readouterr().out
    assert main(["files", str(source), "--batch-size", "1"]) == 0
    output = capsys.readouterr().out
    assert "2 received = 1 accepted + 1 rejected + 0 duplicates" in output
    assert "1  unknown_unit" in output
    assert main(["files", str(source)]) == 0
    assert "already ingested, skipped" in capsys.readouterr().out
    assert main(["files", str(source.parent / "missing.csv")]) == 1
    assert "does not exist" in capsys.readouterr().err

    with owner.begin() as connection:
        connection.execute(text("ALTER TABLE ingestion_runs RENAME TO away"))
    try:
        assert main(["files", str(source)]) == 1
        assert capsys.readouterr().err == "error: database: UndefinedTable\n"
    finally:
        with owner.begin() as connection:
            connection.execute(text("ALTER TABLE away RENAME TO ingestion_runs"))

    with pytest.raises(SystemExit):
        main(["files", str(source), "--batch-size", "0"])


def test_the_catalog_in_memory_matches_the_file(db: Engine) -> None:
    with db.connect() as connection:
        catalog = load_catalog(connection)
    assert catalog.tests["GLU"].factors == {"mg/dL": 1.0, "mmol/L": 18.016}
    assert len(catalog.instruments) == 24
