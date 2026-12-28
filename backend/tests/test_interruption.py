"""A load that is cut off in the middle of a batch, and what the next one makes of it."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import ingestion_benchmark
import pytest
from sqlalchemy import Connection, Engine, create_engine, text

from app.ingestion import loading
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import INTERRUPTED, ingest
from tests.conftest import IngestionDatabase
from tests.test_ingestion import write
from tests.test_validation import row

pytestmark = pytest.mark.integration

BATCH = 10
# Several rows of every kind: new, updated, repeated and refused.
ROWS = [
    row(
        "queued" if n % 6 == 0 else "completed",
        record_id=f"REC-{n - 1 if n % 6 == 1 or n % 9 == 0 else n:02d}",
        sample_id=f"SMP-{n - 1 if n % 6 == 1 or n % 9 == 0 else n:02d}",
        reagent_batch_id="" if n % 6 == 0 else f"RB-{n // 20}",
        **({"unit": "??"} if n % 7 == 0 else {}),
    )
    for n in range(60)
]
# Everything that was stored, without the ids, which may have gaps after a rollback.
CONTENT = (
    """SELECT source_record_id, s.code, b.code, r.status, r.value, r.started_at, r.completed_at,
              r.arrived_at, r.instrument_id, r.qc_status, r.instrument_status, r.converted_from
       FROM test_results r JOIN samples s ON s.id = sample_id
       LEFT JOIN reagent_batches b ON b.id = reagent_batch_id ORDER BY 1""",
    "SELECT code, laboratory_id, collected_at, arrived_at FROM samples ORDER BY 1",
    "SELECT source_line, reason, errors, raw, occurred_at FROM rejected_records ORDER BY 1",
    "SELECT status, received, accepted, rejected, duplicates, last_line FROM ingestion_runs",
)


def content(db: Engine) -> list[list[tuple[Any, ...]]]:
    with db.connect() as connection:
        return [[tuple(r) for r in connection.execute(text(sql))] for sql in CONTENT]


@pytest.fixture
def db(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    engine = create_engine(ingestion_db.api_url)
    empty(ingestion_db, engine)
    yield engine
    engine.dispose()


@pytest.fixture
def owner(ingestion_db: IngestionDatabase) -> Iterator[Connection]:
    engine = create_engine(ingestion_db.owner_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        yield connection
    engine.dispose()


def empty(ingestion_db: IngestionDatabase, db: Engine) -> None:
    ingestion_db.clear()
    with db.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))


def wait_until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


@pytest.mark.parametrize("cause", ["process killed", "connection lost"])
def test_an_interrupted_load_continues_as_if_nothing_had_happened(
    db: Engine, owner: Connection, ingestion_db: IngestionDatabase, tmp_path: Path, cause: str
) -> None:
    source = write(tmp_path / "rows.jsonl", ROWS)
    list(ingest(db, [source], batch_size=BATCH))
    expected = content(db)
    assert all(expected)
    empty(ingestion_db, db)

    # Another transaction holds a record id of the fourth batch, so the load has to wait there
    # after it has written that batch's samples. That makes the moment of the failure certain.
    blocker = create_engine(ingestion_db.owner_url)
    ours = "FROM pg_stat_activity WHERE application_name = 'labflow-ingestion'"
    with blocker.connect() as blocking:
        blocking.execute(
            text("""
            WITH run AS (INSERT INTO ingestion_runs (source_name, source_format, source_sha256)
                         VALUES ('blocker', 'csv', repeat('0', 64)) RETURNING id),
                 sample AS (INSERT INTO samples (code, laboratory_id, collected_at, arrived_at)
                            SELECT 'blocker', min(id), now(), now() FROM laboratories
                            RETURNING id, laboratory_id, arrived_at)
            INSERT INTO test_results (ingestion_run_id, sample_id, laboratory_id, arrived_at,
                                      test_definition_id, department_id, status, source_record_id)
            SELECT run.id, s.id, s.laboratory_id, s.arrived_at, t.id, t.department_id, 'queued',
                   'REC-38' FROM run, sample s, test_definitions t LIMIT 1""")
        )
        process = subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "app.ingestion", "files", source, "--batch-size", str(BATCH)],
            env={**os.environ, "LABFLOW_DATABASE_URL": ingestion_db.api_url},
            stderr=subprocess.PIPE,
            text=True,
        )
        wait_until(lambda: owner.scalar(text(f"SELECT count(*) {ours}"
                                             " AND wait_event_type = 'Lock'")) == 1)  # fmt: skip
        if cause == "process killed":
            process.kill()
        else:
            owner.execute(text(f"SELECT pg_terminate_backend(pid) {ours}"))
        _, errors = process.communicate(timeout=20)
        blocking.rollback()
    blocker.dispose()
    if cause == "connection lost":
        assert (process.returncode, errors) == (1, "error: database: AdminShutdown\n")
    # PostgreSQL notices a vanished client only when the statement it was running ends.
    wait_until(lambda: owner.scalar(text(f"SELECT count(*) {ours}")) == 0)

    # Three batches are complete, and nothing of the fourth is there.
    results, samples, rejected, runs = content(db)
    assert [(r[0], r[1], r[-1]) for r in runs] == [("running", 3 * BATCH, 3 * BATCH)]
    assert max(r[0] for r in results) < "REC-30"
    assert max(s[0] for s in samples) < "SMP-30"
    assert max(r[0] for r in rejected) <= 3 * BATCH

    owner.execute(text("UPDATE ingestion_runs SET active_seconds = 100"))
    (summary,) = ingest(db, [source], batch_size=7)
    assert summary.resumed_after == 3 * BATCH
    assert 100 < summary.seconds < 120  # The first attempt's work counts, the pause does not.
    assert content(db) == expected
    assert owner.execute(text("SELECT attempts, error FROM ingestion_runs")).all() == [(2, None)]
    assert [run.skipped for run in ingest(db, [source])] == [True]


def test_an_interrupted_run_does_not_look_active_forever(
    db: Engine, owner: Connection, tmp_path: Path
) -> None:
    """Its file may never come back, so any later ingestion closes it."""
    owner.execute(
        text("""INSERT INTO ingestion_runs (source_name, source_format, source_sha256, status,
                                            started_at)
                VALUES ('gone.csv', 'csv', repeat('0', 64), 'running', now())""")
    )
    list(ingest(db, [write(tmp_path / "rows.jsonl", ROWS)]))
    runs = owner.execute(text("SELECT status, error FROM ingestion_runs ORDER BY id")).all()
    assert runs == [("failed", INTERRUPTED), ("succeeded", None)]


@pytest.mark.parametrize("method", ingestion_benchmark.WRITERS)
def test_every_benchmarked_method_stores_the_same(
    db: Engine,
    ingestion_db: IngestionDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
) -> None:
    source = write(tmp_path / "rows.jsonl", ROWS)
    list(ingest(db, [source]))
    expected = content(db)
    empty(ingestion_db, db)
    monkeypatch.setattr(loading, "copy_rows", ingestion_benchmark.WRITERS[method])
    list(ingest(db, [source]))
    assert content(db) == expected
