"""Ingest a file: one run, committed batch by batch, with every row accounted for."""

import hashlib
import logging
import time
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from itertools import batched, dropwhile
from pathlib import Path
from typing import Any

import psycopg
from sqlalchemy import (
    Connection,
    Engine,
    bindparam,
    create_engine,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.ingestion import loading
from app.ingestion.catalog import Catalog, load_catalog
from app.ingestion.loading import BATCHES, RESULTS, SAMPLES, table_of
from app.ingestion.resolution import BatchFacts, Known, SampleFacts, Verdict, resolve
from app.ingestion.sources import (
    SourceError,
    SourceFormat,
    SourceRow,
    detect_format,
    read_rows,
)
from app.ingestion.validation import Problem, Reason, Record, find_origin, validate
from app.models import IngestionRun, RejectedRecord, RunStatus

logger = logging.getLogger("labflow.ingestion")

DEFAULT_BATCH_SIZE = 5_000
INGESTION_LOCK = 727_002  # migrations use 727001


RUNS, REJECTED = table_of(IngestionRun), table_of(RejectedRecord)
# COPY bypasses SQLAlchemy, so its errors arrive unwrapped.
DATABASE_ERRORS = (SQLAlchemyError, psycopg.Error)
INTERRUPTED = "the process stopped before the run was finished"


class IngestionBusyError(Exception):
    """Another process is ingesting. Two at once could both accept the same record."""


@dataclass(frozen=True, slots=True)
class Source:
    path: Path
    name: str  # an uploaded file is not stored under the name it had
    format: SourceFormat


@dataclass(slots=True)
class RunSummary:
    source: str
    run_id: int | None = None
    skipped: bool = False  # the same file was already ingested completely
    resumed_after: int | None = None  # the last line that an earlier attempt stored
    error: str | None = None  # why the file could not be read to its end
    received: int = 0
    accepted: int = 0
    rejected: int = 0
    duplicates: int = 0
    reasons: Counter[str] = field(default_factory=Counter)
    seconds: float = 0.0  # time spent working, over all attempts

    @property
    def records_per_second(self) -> float:
        return self.received / self.seconds if self.seconds else 0.0

    def as_fields(self) -> dict[str, Any]:
        fields = asdict(self)
        fields["reasons"] = dict(self.reasons.most_common())
        fields["seconds"] = round(self.seconds, 2)
        return fields


def ingestion_engine(settings: Settings, name: str = "labflow-ingestion") -> Engine:
    """Like the API's engine, but statements may take longer and there is one connection."""
    return create_engine(
        str(settings.database_url),
        pool_size=1,
        max_overflow=0,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_s,
            "application_name": name,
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
    """Ingest files, and all files of folders. See `ingest_sources`."""
    sources = [Source(path, path.name, detect_format(path)) for path in find_files(paths)]
    return ingest_sources(engine, sources, batch_size, again)


def ingest_sources(
    engine: Engine,
    sources: Sequence[Source],
    batch_size: int = DEFAULT_BATCH_SIZE,
    again: bool = False,
) -> Iterator[RunSummary]:
    """Ingest files one after another. Files that were already ingested are skipped, and an
    unfinished one continues where it stopped, so repeating a call is always safe.

    A file that cannot be read to its end is reported in its summary and does not hold up the
    files after it. A database error ends the whole ingestion, because it would hit them too.
    """
    with _only_ingestion(engine) as connection:
        _close_abandoned_runs(connection)
        catalog = load_catalog(connection)
        connection.commit()
        for source in sources:
            yield _ingest_file(connection, source, catalog, batch_size, again)


def close_abandoned_runs(engine: Engine) -> None:
    with _only_ingestion(engine) as connection:
        _close_abandoned_runs(connection)


@contextmanager
def _only_ingestion(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as connection:
        if not connection.scalar(select(func.pg_try_advisory_lock(INGESTION_LOCK))):
            raise IngestionBusyError("another ingestion is running")
        # PostgreSQL keeps the plans of the foreign key checks for the whole session. Made while
        # the tables are nearly empty, they read whole tables, and go on doing that for every row
        # after the tables have grown. Ingestion only looks rows up by key.
        connection.execute(text("SET enable_seqscan = off"))
        connection.commit()
        try:
            yield connection
        finally:
            # Lock and setting belong to the session, which would otherwise return to the pool.
            connection.invalidate()


def _close_abandoned_runs(connection: Connection) -> None:
    """A killed process cannot say that its run ended. This one holds the ingestion lock, which
    proves that nobody is working on a run that is still marked as running."""
    abandoned = connection.scalars(
        update(RUNS)
        .where(RUNS.c.status == RunStatus.RUNNING)
        .values(status=RunStatus.FAILED, finished_at=func.now(), error=INTERRUPTED)
        .returning(RUNS.c.id)
    ).all()
    connection.commit()
    if abandoned:
        logger.warning("found interrupted runs", extra={"fields": {"runs": list(abandoned)}})


def _open_run(
    connection: Connection, source: Source, digest: str, again: bool
) -> tuple[RunSummary, int]:
    """Start or continue the run of a file. Also returns the last line already stored."""
    summary = RunSummary(source.name)
    runs = connection.execute(
        select(RUNS)
        # The same bytes read as another format would have other line numbers.
        .where(RUNS.c.source_sha256 == digest, RUNS.c.source_format == source.format.value)
        .order_by(RUNS.c.id.desc())
    ).all()
    if runs and not again:
        run = runs[0]
        # A pending run was asked for, so it must not be left waiting.
        if run.status is not RunStatus.PENDING and any(
            earlier.status is RunStatus.SUCCEEDED for earlier in runs
        ):
            summary.skipped = True
            return summary, 0
        connection.execute(
            update(RUNS)
            .where(RUNS.c.id == run.id)
            .values(
                status=RunStatus.RUNNING,
                started_at=func.coalesce(RUNS.c.started_at, func.now()),
                finished_at=None,
                error=None,
                attempts=RUNS.c.attempts + 1,
            )
        )
        summary.run_id, summary.resumed_after = run.id, run.last_line
        for field_name in ("received", "accepted", "rejected", "duplicates"):
            setattr(summary, field_name, getattr(run, field_name))
        summary.seconds = run.active_seconds
        reasons = select(REJECTED.c.reason, func.count()).group_by(REJECTED.c.reason)
        for reason, count in connection.execute(
            reasons.where(REJECTED.c.ingestion_run_id == run.id)
        ):
            summary.reasons[reason] = count
        return summary, run.last_line

    summary.run_id = connection.scalars(
        insert(RUNS)
        .values(
            source_name=source.name,
            source_format=source.format.value,
            source_sha256=digest,
            status=RunStatus.RUNNING,
            started_at=func.now(),
            attempts=1,
        )
        .returning(RUNS.c.id)
    ).one()
    return summary, 0


def _ingest_file(
    connection: Connection, source: Source, catalog: Catalog, batch_size: int, again: bool
) -> RunSummary:
    began = time.monotonic()
    with source.path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        file.seek(0)
        with connection.begin():
            summary, last_line = _open_run(connection, source, digest, again)
        if summary.skipped:
            logger.info("file was already ingested", extra={"fields": {"source": source.name}})
            return summary

        earlier = summary.seconds
        try:
            rows = dropwhile(lambda row: row.line <= last_line, read_rows(file, source.format))
            for batch in batched(rows, batch_size):
                # Rows, rejections and counts are committed together or not at all.
                with connection.begin():
                    _store_batch(connection, batch, catalog, summary)
                    summary.seconds = earlier + time.monotonic() - began
                    _save_progress(connection, summary, batch[-1].line)
            _finish(connection, summary, RunStatus.SUCCEEDED)
        except SourceError as error:
            summary.error = str(error)
            _finish(connection, summary, RunStatus.FAILED)
        except BaseException as error:
            summary.error = _describe(error)
            # A new connection would not hold the ingestion lock, so another process may have
            # this run by then. The next ingestion closes it instead.
            if not connection.invalidated:
                with suppress(*DATABASE_ERRORS):  # The original error matters more.
                    connection.rollback()
                    _finish(connection, summary, RunStatus.FAILED)
            raise
    logger.info("file ingested", extra={"fields": summary.as_fields()})
    return summary


def _describe(error: BaseException) -> str:
    if isinstance(error, KeyboardInterrupt | SystemExit):
        return INTERRUPTED
    # The text of a database error repeats the rows it was given. They do not belong here.
    return type(getattr(error, "orig", None) or error).__name__


def _save_progress(connection: Connection, summary: RunSummary, last_line: int) -> None:
    connection.execute(
        update(RUNS)
        .where(RUNS.c.id == summary.run_id)
        .values(
            received=summary.received,
            accepted=summary.accepted,
            rejected=summary.rejected,
            duplicates=summary.duplicates,
            active_seconds=summary.seconds,
            last_line=last_line,
        )
    )


def _finish(connection: Connection, summary: RunSummary, status: RunStatus) -> None:
    with connection.begin():
        connection.execute(
            update(RUNS)
            .where(RUNS.c.id == summary.run_id)
            .values(status=status, finished_at=func.now(), error=summary.error)
        )


def _store_batch(
    connection: Connection, rows: Sequence[SourceRow], catalog: Catalog, summary: RunSummary
) -> None:
    assert summary.run_id is not None  # noqa: S101 - narrows the type for mypy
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
        rejected.append(_rejection(summary.run_id, row, result, catalog))

    loading.store_records(connection, summary.run_id, accepted.values(), stored)
    loading.copy_rows(connection, REJECTED, rejected)

    summary.received += len(rows)
    summary.rejected += len(rejected)
    summary.duplicates += duplicates
    # Not len(accepted): a test that moved from queued to completed used two rows.
    summary.accepted += len(rows) - len(rejected) - duplicates
    summary.reasons.update(row["reason"] for row in rejected)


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
