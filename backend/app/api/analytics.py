"""Operational analytics. docs/API.md defines the metrics."""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app import analytics
from app.api.dependencies import (
    AnalyticsQuery,
    Database,
    PlaceQuery,
    ThroughputQuery,
    TurnaroundQuery,
    UtilizationQuery,
    build_scope,
    data_period,
)
from app.models import Department, Laboratory, TestDefinition
from app.schemas.analytics import (
    DataQuality,
    FilterOptions,
    Overview,
    TestCategory,
    Throughput,
    TurnaroundTimes,
    Utilization,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/filters")
def get_filters(connection: Database) -> FilterOptions:
    """The values the other endpoints accept, and the period that has data."""
    offered: dict[str, list[str]] = {}
    for category, department in connection.execute(
        select(TestDefinition.category, Department.name)
        .join(Department, Department.id == TestDefinition.department_id)
        .distinct()
        .order_by(TestDefinition.category, Department.name)
    ):
        offered.setdefault(category, []).append(department)
    return FilterOptions(
        laboratories=list(connection.scalars(select(Laboratory.code).order_by(Laboratory.id))),
        departments=list(connection.scalars(select(Department.name).order_by(Department.id))),
        test_categories=[TestCategory(name=n, departments=d) for n, d in offered.items()],
        data=data_period(connection),
    )


@router.get("/overview")
def get_overview(connection: Database, query: Annotated[AnalyticsQuery, Query()]) -> Overview:
    """The main figures for a period."""
    return analytics.overview(connection, build_scope(connection, query))


@router.get("/throughput")
def get_throughput(connection: Database, query: Annotated[ThroughputQuery, Query()]) -> Throughput:
    """Arrived, completed, failed and open tests per hour or day. Quiet intervals have zeros."""
    scope = build_scope(connection, query)
    return analytics.throughput(connection, scope, query.interval, query.group_by)


@router.get("/turnaround-times")
def get_turnaround_times(
    connection: Database, query: Annotated[TurnaroundQuery, Query()]
) -> TurnaroundTimes:
    """How long completed tests took, split into waiting and processing."""
    return analytics.turnaround_times(connection, build_scope(connection, query), query.group_by)


@router.get("/utilization")
def get_utilization(
    connection: Database, query: Annotated[UtilizationQuery, Query()]
) -> Utilization:
    """How much of the period each instrument was running, and how often its tests failed."""
    scope = build_scope(connection, query)
    return analytics.utilization(connection, scope, query.limit, query.after)


@router.get("/data-quality")
def get_data_quality(connection: Database, query: Annotated[PlaceQuery, Query()]) -> DataQuality:
    """Accepted and rejected rows per day, and why rows were rejected."""
    return analytics.data_quality(connection, build_scope(connection, query))
