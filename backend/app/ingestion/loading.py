"""Write the accepted records of one batch, inside the caller's transaction.

New rows go straight into their tables with COPY, the fastest of the ways that were measured
(benchmarks/ingestion_benchmark.py). COPY cannot change stored rows, so updates pass through a
temporary staging table. Conflicts are already resolved by then, and only one ingestion runs at
a time. If either were wrong, a unique constraint would stop the whole batch.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from sqlalchemy import Connection, Table, bindparam, column, func, select, table, text, update
from sqlalchemy.dialects.postgresql import JSONB

from app.ingestion.validation import Record
from app.models import ReagentBatch, Sample, TestResult

Row = Mapping[str, Any]


def table_of(model: Any) -> Table:
    found = model.__table__
    assert isinstance(found, Table)  # noqa: S101 - narrows the type for mypy
    return found


SAMPLES, BATCHES, RESULTS = table_of(Sample), table_of(ReagentBatch), table_of(TestResult)

# What may change when a test makes progress. Its identity may not.
CHANGING = (
    "ingestion_run_id", "started_at", "completed_at", "value", "reagent_batch_id", "status",
    "qc_status", "instrument_status", "instrument_id", "converted_from",
)  # fmt: skip
STAGED = table("staged_updates", column("source_record_id"), *map(column, CHANGING))


def copy_rows(connection: Connection, target: Table, rows: Sequence[Row]) -> None:
    """Append rows with COPY. They must all have the same columns.

    Errors are psycopg's own, because SQLAlchemy has no COPY and does not see them.
    """
    if not rows:
        return
    names = list(rows[0])
    is_json = [isinstance(target.c[name].type, JSONB) for name in names]
    _copy(
        connection,
        target.name,
        names,
        ([Jsonb(row[n]) if j else row[n] for n, j in zip(names, is_json, strict=True)]
         for row in rows),
    )  # fmt: skip


def _copy(connection: Connection, target: str, names: Sequence[str], rows: Any) -> None:
    driver = connection.connection.driver_connection
    assert driver is not None  # noqa: S101 - narrows the type for mypy
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(target), sql.SQL(", ").join(map(sql.Identifier, names))
    )
    try:
        with driver.cursor() as cursor, cursor.copy(statement) as copy:
            for row in rows:
                copy.write_row(row)
    except psycopg.Error:
        if driver.closed:
            # SQLAlchemy does this for its own statements. Without it, the rollback that
            # follows would fail and hide the original error.
            connection.invalidate()
        raise


def _ids(connection: Connection, target: Table, codes: set[str]) -> dict[str, int]:
    wanted = target.c.code == func.any(bindparam("codes", list(codes)))
    found = connection.execute(select(target.c.code, target.c.id).where(wanted))
    return {row.code: row.id for row in found}


def _ids_with_new(connection: Connection, target: Table, rows: Mapping[str, Row]) -> dict[str, int]:
    """The id of every code in `rows`, after storing the codes that are not known yet."""
    ids = _ids(connection, target, set(rows))
    if new := {code: row for code, row in rows.items() if code not in ids}:
        copy_rows(connection, target, list(new.values()))
        ids |= _ids(connection, target, set(new))  # COPY does not return the ids it assigned.
    return ids


def store_records(
    connection: Connection, run_id: int, records: Collection[Record], stored: frozenset[str]
) -> None:
    """Store results, after the samples and reagent batches they refer to. Records named in
    `stored` are in the database already and are updated."""
    if not records:
        return
    samples: dict[str, Row] = {}
    batches: dict[str, Row] = {}
    for record in records:
        samples[record.sample_id] = {
            "code": record.sample_id,
            "laboratory_id": record.laboratory_id,
            "collected_at": record.collected_at,
            "arrived_at": record.arrived_at,
        }
        if record.reagent_batch:
            batches[record.reagent_batch] = {
                "code": record.reagent_batch,
                "laboratory_id": record.laboratory_id,
                "department_id": record.department_id,
            }
    sample_ids = _ids_with_new(connection, SAMPLES, samples)
    batch_ids = _ids_with_new(connection, BATCHES, batches)

    new: list[Row] = []
    changed: list[Row] = []
    for record in records:
        row = {
            "ingestion_run_id": run_id,
            "sample_id": sample_ids[record.sample_id],
            "arrived_at": record.arrived_at,
            "started_at": record.started_at,
            "completed_at": record.completed_at,
            "value": record.value,
            "reagent_batch_id": batch_ids[record.reagent_batch] if record.reagent_batch else None,
            "status": record.status,
            "qc_status": record.qc_status,
            "instrument_status": record.instrument_status,
            "laboratory_id": record.laboratory_id,
            "department_id": record.department_id,
            "test_definition_id": record.test_definition_id,
            "instrument_id": record.instrument_id,
            "source_record_id": record.record_id,
            "converted_from": record.converted_from,
        }
        (changed if record.record_id in stored else new).append(row)
    copy_rows(connection, RESULTS, new)
    if changed:
        _update_results(connection, changed)


def _update_results(connection: Connection, rows: Sequence[Row]) -> None:
    names = [c.name for c in STAGED.c]
    connection.execute(
        # Created from the real table, so that the column types cannot differ.
        text(
            f"CREATE TEMP TABLE staged_updates ON COMMIT DROP AS"  # noqa: S608 - constants
            f" SELECT {', '.join(names)} FROM test_results WITH NO DATA"
        )
    )
    _copy(connection, STAGED.name, names, ([row[name] for name in names] for row in rows))
    connection.execute(
        update(RESULTS)
        .where(RESULTS.c.source_record_id == STAGED.c.source_record_id)
        .values({name: STAGED.c[name] for name in CHANGING})
    )
