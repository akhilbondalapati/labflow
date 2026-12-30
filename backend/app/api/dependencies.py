"""What the endpoints share: a connection, the filters and the paging parameters."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any, Self

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Connection, Engine, func, select

from app.analytics import GroupBy, Interval, Scope
from app.core.errors import InvalidQueryError
from app.models import DailyTests, Department, Instrument, Laboratory, TestDefinition
from app.models.analysis import Category, Measure, Severity
from app.models.ingestion import RunStatus
from app.schemas.common import Period

DEFAULT_DAYS = 30
MAX_DAYS = 366
MAX_PAGE = 200


def _connect(request: Request) -> Iterator[Connection]:
    """One read-only snapshot per request, so that the numbers in a response agree with each
    other while an ingestion is running."""
    engine: Engine = request.app.state.engine
    options = {"isolation_level": "REPEATABLE READ", "postgresql_readonly": True}
    with engine.connect().execution_options(**options) as connection:
        yield connection


Database = Annotated[Connection, Depends(_connect)]

# PostgreSQL cannot store a NUL character, and no code contains a control character.
Code = Annotated[
    str, StringConstraints(min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")
]
# Far enough from the limits of the date type for arithmetic to be safe.
Day = Annotated[date, Field(ge=date(1970, 1, 1), le=date(2999, 12, 31))]
Identifier = Annotated[int, Field(ge=0, le=2**63 - 1)]


class ListQuery(BaseModel):
    # A misspelled filter must not be ignored, or the answer would look filtered. This also
    # means that a query model must contain every parameter of its endpoint.
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(50, ge=1, le=MAX_PAGE)
    after: Identifier | None = Field(None, description="next_after of the previous page")


class PlaceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: Day | None = Field(None, description="First UTC day. 30 days in total if omitted.")
    end_date: Day | None = Field(
        None, description="Last UTC day, included. The last day with data if omitted."
    )
    laboratory: Code | None = Field(None, examples=["LAB-01"])
    department: Code | None = Field(None, examples=["hematology"])
    instrument: Code | None = Field(None, examples=["LAB-01-HEM-01"])

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


class AnalyticsQuery(PlaceQuery):
    test_category: Code | None = Field(None, examples=["Electrolytes"])


class ThroughputQuery(AnalyticsQuery):
    interval: Interval = Interval.DAY
    group_by: GroupBy | None = None


class TurnaroundQuery(AnalyticsQuery):
    group_by: GroupBy = GroupBy.DEPARTMENT


class UtilizationQuery(AnalyticsQuery, ListQuery):
    pass


class InstrumentQuery(ListQuery):
    laboratory: Code | None = Field(None, examples=["LAB-01"])
    department: Code | None = Field(None, examples=["hematology"])


class SampleQuery(ListQuery):
    laboratory: Code | None = Field(None, examples=["LAB-01"])
    start_date: Day | None = Field(None, description="First UTC day of arrival")
    end_date: Day | None = Field(None, description="Last UTC day of arrival, included")


class JobQuery(ListQuery):
    status: RunStatus | None = None


class RejectionQuery(ListQuery):
    reason: Code | None = Field(None, examples=["missing_field"])


class AnomalyQuery(ListQuery):
    laboratory: Code | None = Field(None, examples=["LAB-01"])
    department: Code | None = Field(None, examples=["hematology"])
    instrument: Code | None = Field(None, examples=["LAB-01-HEM-01"])
    category: Category | None = None
    severity: Severity | None = None
    active: bool | None = Field(None, description="true for anomalies that are not over yet")
    start_date: Day | None = Field(None, description="First UTC day of detection")
    end_date: Day | None = Field(None, description="Last UTC day of detection, included")


class ForecastGroupBy(StrEnum):
    LABORATORY = "laboratory"
    DEPARTMENT = "department"
    INSTRUMENT = "instrument"
    TEST_CATEGORY = "test_category"


class ForecastQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    laboratory: Code | None = Field(None, examples=["LAB-01"])
    department: Code | None = Field(None, examples=["hematology"])
    instrument: Code | None = Field(None, examples=["LAB-01-HEM-01"])
    test_category: Code | None = Field(None, examples=["Electrolytes"])
    measure: Measure = Field(
        Measure.TESTS, description="samples are not forecast by instrument or test category"
    )
    group_by: ForecastGroupBy | None = None


def midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def data_period(connection: Connection) -> Period | None:
    days = select(func.min(DailyTests.day), func.max(DailyTests.day)).where(DailyTests.arrived > 0)
    first, last = connection.execute(days).one()
    return Period(start_date=first, end_date=last) if first else None


def _id_of(connection: Connection, name: str, model: Any, column: Any, code: str | None) -> Any:
    if code is None:
        return None
    found = connection.scalar(select(model.id).where(column == code))
    if found is None:
        # An empty answer would look like a quiet laboratory rather than a typing error.
        raise InvalidQueryError(name, f"unknown {name}")
    return found


def laboratory_id(connection: Connection, code: str | None) -> int | None:
    found: int | None = _id_of(connection, "laboratory", Laboratory, Laboratory.code, code)
    return found


def department_id(connection: Connection, name: str | None) -> int | None:
    found: int | None = _id_of(connection, "department", Department, Department.name, name)
    return found


def instrument_id(connection: Connection, code: str | None) -> int | None:
    found: int | None = _id_of(connection, "instrument", Instrument, Instrument.code, code)
    return found


def test_category_ids(connection: Connection, category: str) -> tuple[int, ...]:
    tests = tuple(
        connection.scalars(select(TestDefinition.id).where(TestDefinition.category == category))
    )
    if not tests:
        raise InvalidQueryError("test_category", "unknown test category")
    return tests


def build_scope(connection: Connection, query: PlaceQuery) -> Scope:
    end = query.end_date
    if end is None:
        data = data_period(connection)
        end = data.end_date if data else datetime.now(UTC).date()
    start = query.start_date or end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end:
        raise InvalidQueryError("start_date", f"is after the last day with data, {end}")
    if (end - start).days >= MAX_DAYS:
        raise InvalidQueryError("start_date", f"a period may have at most {MAX_DAYS} days")

    category = query.test_category if isinstance(query, AnalyticsQuery) else None
    tests = None if category is None else test_category_ids(connection, category)
    return Scope(
        since=midnight(start),
        until=midnight(end + timedelta(days=1)),
        laboratory_id=laboratory_id(connection, query.laboratory),
        department_id=department_id(connection, query.department),
        instrument_id=instrument_id(connection, query.instrument),
        test_ids=tests,
    )
