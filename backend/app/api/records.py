"""Instruments, samples and ingestion jobs. Every list is read in pages, by key instead of by
offset, so that a late page is as fast as the first and new rows do not shift the others."""

from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query
from sqlalchemy import Row, Select, func, select

from app.analytics import OPEN, instrument_page
from app.api.dependencies import (
    Code,
    Database,
    Identifier,
    InstrumentQuery,
    JobQuery,
    RejectionQuery,
    SampleQuery,
    department_id,
    laboratory_id,
    midnight,
)
from app.models import (
    Department,
    IngestionRun,
    Instrument,
    Laboratory,
    ReagentBatch,
    RejectedRecord,
    Sample,
    TestDefinition,
)
from app.models import TestResult as Result
from app.schemas.common import Page
from app.schemas.records import (
    IngestionJob,
    IngestionJobDetail,
    InstrumentItem,
    RejectedRow,
    SampleDetail,
    SampleItem,
    SampleTest,
)

router = APIRouter()

# A row may have 64 KiB, and a page of such rows would be 13 MB.
MAX_RAW = 2_000


def _newest_first(
    connection: Database, query: Select[*tuple[Any, ...]], key: Any, limit: int, after: int | None
) -> tuple[list[Row[Any]], int | None]:
    if after is not None:
        query = query.where(key < after)
    rows = list(connection.execute(query.order_by(key.desc()).limit(limit + 1)))
    return rows[:limit], rows[limit - 1].id if len(rows) > limit else None


@router.get("/instruments", tags=["records"])
def list_instruments(
    connection: Database, query: Annotated[InstrumentQuery, Query()]
) -> Page[InstrumentItem]:
    conditions = []
    if (laboratory := laboratory_id(connection, query.laboratory)) is not None:
        conditions.append(Instrument.laboratory_id == laboratory)
    if (department := department_id(connection, query.department)) is not None:
        conditions.append(Instrument.department_id == department)
    rows, next_after = instrument_page(connection, conditions, query.limit, query.after)
    items = [
        InstrumentItem(code=r.code, laboratory=r.laboratory, department=r.department) for r in rows
    ]
    return Page(items=items, next_after=next_after)


@router.get("/samples", tags=["records"])
def list_samples(connection: Database, query: Annotated[SampleQuery, Query()]) -> Page[SampleItem]:
    """Samples, the last ones ingested first."""
    wanted = select(
        Sample.id,
        Sample.code,
        Laboratory.code.label("laboratory"),
        Sample.collected_at,
        Sample.arrived_at,
    ).join(Laboratory, Laboratory.id == Sample.laboratory_id)
    if (laboratory := laboratory_id(connection, query.laboratory)) is not None:
        wanted = wanted.where(Sample.laboratory_id == laboratory)
    if query.start_date:
        wanted = wanted.where(Sample.arrived_at >= midnight(query.start_date))
    if query.end_date:
        wanted = wanted.where(Sample.arrived_at < midnight(query.end_date + timedelta(days=1)))
    rows, next_after = _newest_first(connection, wanted, Sample.id, query.limit, query.after)
    # One further query for the whole page, not one per sample.
    counts = {
        row.sample_id: row
        for row in connection.execute(
            select(
                Result.sample_id,
                func.count().label("tests"),
                func.count().filter(OPEN).label("open"),
            )
            .where(Result.sample_id.in_([row.id for row in rows]))
            .group_by(Result.sample_id)
        )
    }
    items = [
        SampleItem(
            code=row.code,
            laboratory=row.laboratory,
            collected_at=row.collected_at,
            arrived_at=row.arrived_at,
            tests=counts[row.id].tests if row.id in counts else 0,
            open_tests=counts[row.id].open if row.id in counts else 0,
        )
        for row in rows
    ]
    return Page(items=items, next_after=next_after)


@router.get("/samples/{code}", tags=["records"])
def get_sample(connection: Database, code: Annotated[Code, Path()]) -> SampleDetail:
    """One sample with all its tests."""
    sample = connection.execute(
        select(
            Sample.id,
            Sample.code,
            Laboratory.code.label("laboratory"),
            Sample.collected_at,
            Sample.arrived_at,
        )
        .join(Laboratory, Laboratory.id == Sample.laboratory_id)
        .where(Sample.code == code)
    ).one_or_none()
    if sample is None:
        raise HTTPException(404, "There is no such sample.")
    tests = connection.execute(
        select(
            Result.source_record_id.label("record_id"),
            TestDefinition.code.label("test"),
            TestDefinition.category,
            Department.name.label("department"),
            Result.status,
            Result.started_at,
            Result.completed_at,
            Result.value,
            TestDefinition.unit,
            TestDefinition.reference_low,
            TestDefinition.reference_high,
            Result.qc_status,
            Instrument.code.label("instrument"),
            Result.instrument_status,
            ReagentBatch.code.label("reagent_batch"),
        )
        .join(TestDefinition, TestDefinition.id == Result.test_definition_id)
        .join(Department, Department.id == Result.department_id)
        .outerjoin(Instrument, Instrument.id == Result.instrument_id)
        .outerjoin(ReagentBatch, ReagentBatch.id == Result.reagent_batch_id)
        .where(Result.sample_id == sample.id)
        .order_by(Result.id)
    ).mappings()
    return SampleDetail(
        code=sample.code,
        laboratory=sample.laboratory,
        collected_at=sample.collected_at,
        arrived_at=sample.arrived_at,
        results=[SampleTest(**row) for row in tests],
    )


def job_fields(row: Row[Any]) -> dict[str, Any]:
    fields = dict(row._mapping)
    seconds = row.active_seconds
    return fields | {"records_per_second": round(row.received / seconds, 1) if seconds else None}


@router.get("/ingestion/jobs", tags=["ingestion"])
def list_jobs(connection: Database, query: Annotated[JobQuery, Query()]) -> Page[IngestionJob]:
    """Ingested files, the latest first."""
    wanted = select(IngestionRun.__table__)
    if query.status is not None:
        wanted = wanted.where(IngestionRun.status == query.status)
    rows, next_after = _newest_first(connection, wanted, IngestionRun.id, query.limit, query.after)
    return Page(items=[IngestionJob(**job_fields(row)) for row in rows], next_after=next_after)


@router.get("/ingestion/jobs/{job_id}", tags=["ingestion"])
def get_job(connection: Database, job_id: Identifier) -> IngestionJobDetail:
    """One ingested file, with its rejections counted by reason."""
    row = connection.execute(
        select(IngestionRun.__table__).where(IngestionRun.id == job_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "There is no such ingestion job.")
    count = func.count()
    reasons = connection.execute(
        select(RejectedRecord.reason, count)
        .where(RejectedRecord.ingestion_run_id == job_id)
        .group_by(RejectedRecord.reason)
        .order_by(count.desc(), RejectedRecord.reason)
    )
    return IngestionJobDetail(**job_fields(row), reasons={row[0]: row[1] for row in reasons})


@router.get("/ingestion/jobs/{job_id}/errors", tags=["ingestion"])
def list_rejected_rows(
    connection: Database, job_id: Identifier, query: Annotated[RejectionQuery, Query()]
) -> Page[RejectedRow]:
    """The rows of a file that were rejected, in the order of the file. Here `after` is a line."""
    if connection.scalar(select(IngestionRun.id).where(IngestionRun.id == job_id)) is None:
        raise HTTPException(404, "There is no such ingestion job.")
    line = RejectedRecord.source_line
    wanted = (
        select(
            line,
            RejectedRecord.reason,
            RejectedRecord.errors,
            func.left(RejectedRecord.raw, MAX_RAW).label("raw"),
            (func.length(RejectedRecord.raw) > MAX_RAW).label("raw_truncated"),
        )
        .where(RejectedRecord.ingestion_run_id == job_id, line > (query.after or 0))
        .order_by(line)
        .limit(query.limit + 1)
    )
    if query.reason is not None:
        wanted = wanted.where(RejectedRecord.reason == query.reason)
    rows = connection.execute(wanted).mappings().all()
    items = [RejectedRow.model_validate(dict(row)) for row in rows[: query.limit]]
    return Page(items=items, next_after=items[-1].source_line if len(rows) > query.limit else None)
