"""Ingest a file: one run, committed batch by batch, with every row accounted for."""

import hashlib
import logging
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field
from itertools import batched
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Connection,
    Engine,
    Table,
    bindparam,
    create_engine,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.ingestion.catalog import Catalog, load_catalog
from app.ingestion.resolution import BatchFacts, Known, SampleFacts, Verdict, resolve
from app.ingestion.sources import SourceError, SourceRow, detect_format, read_rows
from app.ingestion.validation import Problem, Reason, Record, find_origin, validate
from app.models import (
    IngestionRun,
    ReagentBatch,
    RejectedRecord,
    RunStatus,
    Sample,
    TestResult,
)

logger = logging.getLogger("labflow.ingestion")

DEFAULT_BATCH_SIZE = 5_000
INGESTION_LOCK = 727_002  # migrations use 727001


def _table(model: Any) -> Table:
    table = model.__table__
    assert isinstance(table, Table)  # noqa: S101 - narrows the type for mypy
    return table


RUNS, REJECTED = _table(IngestionRun), _table(RejectedRecord)
SAMPLES, RESULTS, BATCHES = _table(Sample), _table(TestResult), _table(ReagentBatch)


class IngestionBusyError(Exception):
    """Another process is ingesting. Two at once could both accept the same record."""


@dataclass(slots=True)
class RunSummary:
    source: str
    run_id: int | None = None
    skipped: bool = False  # the same file was already ingested completely
    received: int = 0
    accepted: int = 0
    rejected: int = 0
    duplicates: int = 0
    reasons: Counter[str] = field(default_factory=Counter)
    seconds: float = 0.0

    def as_fields(self) -> dict[str, Any]:
        fields = asdict(self)
        fields["reasons"] = dict(self.reasons.most_common())
        fields["seconds"] = round(self.seconds, 2)
        return fields


def ingestion_engine(settings: Settings) -> Engine:
    """Like the API's engine, but statements may take longer and there is one connection."""
    return create_engine(
        str(settings.database_url),
        pool_size=1,
        max_overflow=0,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_s,
            "application_name": "labflow-ingestion",
            "options": "-c statement_timeout=120000 -c timezone=UTC",
        },
    )


def find_files(paths: Sequence[Path]) -> list[Path]:
    """Expand folders into their files, in name order, so that daily files load by date."""
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            found = sorted(p for p in path.iterdir() if p.is_file() and p.name[0] != ".")
            if not found:
                raise SourceError(f"{path} contains no files")
            files += found
        elif path.is_file():
            files.append(path)
        else:
            raise SourceError(f"{path} does not exist")
    for file in files:
        detect_format(file)  # Refuse an unsupported file before any other is loaded.
    return files


def ingest(
    engine: Engine,
    paths: Sequence[Path],
    batch_size: int = DEFAULT_BATCH_SIZE,
    again: bool = False,
) -> Iterator[RunSummary]:
    """Ingest files one after another. Files that were already ingested are skipped, so a
    folder that receives new files can be ingested repeatedly."""
    files = find_files(paths)
    with engine.connect() as connection:
        if not connection.scalar(select(func.pg_try_advisory_lock(INGESTION_LOCK))):
            raise IngestionBusyError("another ingestion is running")
        connection.commit()
        try:
            catalog = load_catalog(connection)
            connection.commit()
            for path in files:
                yield _ingest_file(connection, path, catalog, batch_size, again)
        finally:
            # The lock belongs to the session, which would otherwise return to the pool.
            connection.invalidate()


def _ingest_file(
    connection: Connection, path: Path, catalog: Catalog, batch_size: int, again: bool
) -> RunSummary:
    source_format = detect_format(path)
    summary = RunSummary(path.name)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        file.seek(0)

        with connection.begin():
            done = select(RUNS.c.id).where(
                RUNS.c.source_sha256 == digest, RUNS.c.status == RunStatus.SUCCEEDED
            )
            if not again and connection.scalar(done.limit(1)) is not None:
                summary.skipped = True
                logger.info("file was already ingested", extra={"fields": {"source": path.name}})
                return summary
            run_id = connection.scalars(
                insert(RUNS)
                .values(
                    source_name=path.name,
                    source_format=source_format.value,
                    source_sha256=digest,
                    status=RunStatus.RUNNING,
                    started_at=func.now(),
                )
                .returning(RUNS.c.id)
            ).one()
            summary.run_id = run_id

        try:
            for rows in batched(read_rows(file, source_format), batch_size):
                # Rows, rejections and counts are committed together or not at all.
                with connection.begin():
                    _store_batch(connection, run_id, rows, catalog, summary)
            _finish(connection, summary, RunStatus.SUCCEEDED)
        except BaseException as error:
            connection.rollback()
            # If the database is what failed, this fails too. The original error matters more.
            with suppress(SQLAlchemyError):
                _finish(connection, summary, RunStatus.FAILED, _describe(error))
            raise
    logger.info("file ingested", extra={"fields": summary.as_fields()})
    return summary


def _describe(error: BaseException) -> str:
    # The text of a database error repeats the rows it was given. They do not belong here.
    if isinstance(error, SourceError):
        return str(error)
    cause = getattr(error, "orig", None) or error
    return type(cause).__name__


def _finish(
    connection: Connection, summary: RunSummary, status: RunStatus, error: str | None = None
) -> None:
    with connection.begin():
        started, finished = connection.execute(
            update(RUNS)
            .where(RUNS.c.id == summary.run_id)
            .values(status=status, finished_at=func.now(), error=error)
            .returning(RUNS.c.started_at, RUNS.c.finished_at)
        ).one()
    summary.seconds = (finished - started).total_seconds()


def _store_batch(
    connection: Connection,
    run_id: int,
    rows: Sequence[SourceRow],
    catalog: Catalog,
    summary: RunSummary,
) -> None:
    checked = [(row, _check(row, catalog)) for row in rows]
    records = [result for _, result in checked if isinstance(result, Record)]
    known = _load_known(connection, records)
    stored = frozenset(known.records)

    accepted: dict[str, Record] = {}
    rejected: list[dict[str, Any]] = []
    duplicates = 0
    for row, result in checked:
        if isinstance(result, Record):
            verdict = resolve(result, known)
            if verdict is Verdict.DUPLICATE:
                duplicates += 1
                continue
            if not isinstance(verdict, Problem):
                accepted[result.record_id] = result  # A later stage replaces an earlier one.
                continue
            result = [verdict]
        rejected.append(_rejection(run_id, row, result, catalog))

    _store_records(connection, run_id, accepted, stored)
    if rejected:
        connection.execute(insert(REJECTED), rejected)

    summary.received += len(rows)
    summary.rejected += len(rejected)
    summary.duplicates += duplicates
    # Not len(accepted): a test that moved from queued to completed used two rows.
    summary.accepted += len(rows) - len(rejected) - duplicates
    summary.reasons.update(row["reason"] for row in rejected)
    connection.execute(
        update(RUNS)
        .where(RUNS.c.id == run_id)
        .values(
            received=summary.received,
            accepted=summary.accepted,
            rejected=summary.rejected,
            duplicates=summary.duplicates,
            last_line=rows[-1].line,
        )
    )


def _check(row: SourceRow, catalog: Catalog) -> Record | list[Problem]:
    if row.problem:
        return [Problem(Reason(row.problem.value))]
    return validate(row.values, catalog)


def _rejection(
    run_id: int, row: SourceRow, problems: Sequence[Problem], catalog: Catalog
) -> dict[str, Any]:
    errors = [{"code": p.reason.value} | ({"field": p.field} if p.field else {}) for p in problems]
    return {
        "ingestion_run_id": run_id,
        "source_line": row.line,
        "reason": problems[0].reason.value,
        "errors": errors,
        "raw": row.raw,
        **asdict(find_origin(row.values, catalog)),
    }


def _load_known(connection: Connection, records: Sequence[Record]) -> Known:
    """Fetch what is stored under any identifier that this batch uses."""

    def matching(column: Any, values: set[str]) -> Any:
        return column == func.any(bindparam("values", list(values)))

    r, s, b = RESULTS.c, SAMPLES.c, BATCHES.c
    found = connection.execute(
        select(
            r.source_record_id.label("record_id"),
            s.code.label("sample_id"),
            r.laboratory_id,
            r.department_id,
            r.test_definition_id,
            s.collected_at,
            s.arrived_at,
            r.status,
            r.instrument_id,
            b.code.label("reagent_batch"),
            r.instrument_status,
            r.started_at,
            r.completed_at,
            r.value,
            r.qc_status,
            r.converted_from,
        )
        .join_from(RESULTS, SAMPLES, s.id == r.sample_id)
        .outerjoin(BATCHES, b.id == r.reagent_batch_id)
        .where(matching(r.source_record_id, {record.record_id for record in records}))
    ).mappings()
    samples = connection.execute(
        select(SAMPLES).where(matching(s.code, {record.sample_id for record in records}))
    )
    batches = connection.execute(
        select(BATCHES).where(
            matching(b.code, {record.reagent_batch for record in records if record.reagent_batch})
        )
    )
    return Known(
        records={row["record_id"]: Record(**row) for row in found},
        samples={
            row.code: SampleFacts(row.laboratory_id, row.collected_at, row.arrived_at)
            for row in samples
        },
        reagent_batches={
            row.code: BatchFacts(row.laboratory_id, row.department_id) for row in batches
        },
    )


def _ids(connection: Connection, table: Table, codes: set[str]) -> dict[str, int]:
    wanted = table.c.code == func.any(bindparam("codes", list(codes)))
    return {row.code: row.id for row in connection.execute(select(table).where(wanted))}


def _store_records(
    connection: Connection, run_id: int, accepted: dict[str, Record], stored: frozenset[str]
) -> None:
    """Insert or update results, after the samples and reagent batches they refer to."""
    if not accepted:
        return
    records = accepted.values()
    sample_ids = _ids(connection, SAMPLES, {record.sample_id for record in records})
    new_samples = {
        record.sample_id: {
            "code": record.sample_id,
            "laboratory_id": record.laboratory_id,
            "collected_at": record.collected_at,
            "arrived_at": record.arrived_at,
        }
        for record in records
        if record.sample_id not in sample_ids
    }
    batch_codes = {record.reagent_batch for record in records if record.reagent_batch}
    batch_ids = _ids(connection, BATCHES, batch_codes)
    new_batches = {
        record.reagent_batch: {
            "code": record.reagent_batch,
            "laboratory_id": record.laboratory_id,
            "department_id": record.department_id,
        }
        for record in records
        if record.reagent_batch and record.reagent_batch not in batch_ids
    }
    if new_samples:
        connection.execute(insert(SAMPLES), list(new_samples.values()))
        sample_ids |= _ids(connection, SAMPLES, set(new_samples))
    if new_batches:
        connection.execute(insert(BATCHES), list(new_batches.values()))
        batch_ids |= _ids(connection, BATCHES, {code for code in new_batches if code})

    inserts: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []
    for record in records:
        values = {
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
        (updates if record.record_id in stored else inserts).append(values)
    if inserts:
        connection.execute(insert(RESULTS), inserts)
    if updates:
        changing = (
            "ingestion_run_id", "started_at", "completed_at", "value", "reagent_batch_id",
            "status", "qc_status", "instrument_status", "instrument_id", "converted_from",
        )  # fmt: skip
        connection.execute(
            update(RESULTS)
            .where(RESULTS.c.source_record_id == bindparam("record"))
            .values({name: bindparam(f"new_{name}") for name in changing}),
            [
                {"record": row["source_record_id"], **{f"new_{n}": row[n] for n in changing}}
                for row in updates
            ],
        )
