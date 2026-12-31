"""How fast and how good LabFlow is: benchmark results, and what this installation does now."""

from pathlib import Path

from fastapi import APIRouter, Request
from sqlalchemy import func, literal, select, union_all

from app.api.dependencies import Database
from app.benchmarks import read_benchmarks
from app.core.response_times import RecentRequests
from app.models import (
    DailyTests,
    DetectedAnomaly,
    IngestionRun,
    InstrumentDay,
    RejectedRecord,
    RunStatus,
    Sample,
    WorkloadForecast,
)
from app.models import TestResult as Result
from app.schemas.performance import (
    Benchmarks,
    DatabaseFigures,
    IngestedSoFar,
    ResponseTimes,
    TableFigures,
)

router = APIRouter(prefix="/performance", tags=["performance"])

# Those that grow with the data. The reference tables have a few dozen rows.
TABLES = (
    Result, Sample, RejectedRecord, IngestionRun, DailyTests, InstrumentDay, DetectedAnomaly,
    WorkloadForecast,
)  # fmt: skip


@router.get("/benchmarks")
def get_benchmarks(request: Request) -> Benchmarks:
    """Saved results of the benchmarks, with the circumstances in which they were measured. They do
    not come from this installation."""
    folder: Path = request.app.state.settings.results_dir
    return read_benchmarks(folder)


@router.get("/database")
def get_database(connection: Database) -> DatabaseFigures:
    """What is stored here, and how fast it was ingested."""
    name = func.to_regclass
    tables = connection.execute(
        union_all(
            *(
                select(
                    literal(model.__tablename__).label("name"),
                    select(func.count()).select_from(model).scalar_subquery().label("rows"),
                    func.pg_table_size(name(model.__tablename__)).label("table_bytes"),
                    func.pg_indexes_size(name(model.__tablename__)).label("index_bytes"),
                )
                for model in TABLES
            )
        )
    ).mappings()
    files, records, seconds = connection.execute(
        select(
            func.count(),
            func.coalesce(func.sum(IngestionRun.received), 0),
            func.coalesce(func.sum(IngestionRun.active_seconds), 0.0),
        ).where(IngestionRun.status == RunStatus.SUCCEEDED)
    ).one()
    size = connection.scalar(select(func.pg_database_size(func.current_database())))
    return DatabaseFigures(
        database_bytes=size or 0,
        tables=sorted(
            (TableFigures.model_validate(dict(row)) for row in tables),
            key=lambda table: -(table.table_bytes + table.index_bytes),
        ),
        ingestion=IngestedSoFar(
            files=files,
            records=records,
            active_seconds=round(seconds, 1),
            records_per_second=round(records / seconds, 1) if seconds else None,
        ),
    )


@router.get("/response-times")
async def get_response_times(request: Request) -> ResponseTimes:
    """How long the latest requests to each endpoint took. Runs in the event loop, where the times
    are written, so that they cannot change while they are read."""
    recent: RecentRequests = request.app.state.recent_requests
    return recent.summary()
