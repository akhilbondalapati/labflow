"""Daily workload of every place, as the forecasts see it.

A test or sample belongs to the UTC day it arrived, as in the analytics. Only accepted records
count, and a day without any is a true zero.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import Connection, Date, cast, func, select

from app.models import DailyTests, Sample, TestDefinition
from app.models import TestResult as Result
from app.models.analysis import Measure

Floats = NDArray[np.float64]
DAY = timedelta(days=1)
# A day counts as complete once something happened in its last hour. Waiting for the next day
# would leave out the newest day of every dataset that ends at midnight.
LAST_HOUR = 23


class Level(StrEnum):
    TOTAL = "total"
    LABORATORY = "laboratory"
    DEPARTMENT = "department"
    LABORATORY_DEPARTMENT = "laboratory_department"
    TEST_CATEGORY = "test_category"
    LABORATORY_TEST_CATEGORY = "laboratory_test_category"
    INSTRUMENT = "instrument"


@dataclass(frozen=True)
class Series:
    """What is counted, and where. None means "all of them"."""

    measure: Measure
    laboratory_id: int | None = None
    department_id: int | None = None
    instrument_id: int | None = None
    test_category: str | None = None

    @property
    def level(self) -> Level:
        if self.instrument_id is not None:
            return Level.INSTRUMENT
        parts = {
            "laboratory": self.laboratory_id,
            "department": self.department_id,
            "test_category": self.test_category,
        }
        return Level("_".join(k for k, v in parts.items() if v is not None) or "total")


@dataclass(frozen=True)
class History:
    first_day: date
    last_day: date
    counts: dict[Series, Floats]  # one number per day, from first_day to last_day

    def since_first_seen(self, series: Series) -> Floats:
        """Leaves out the days before a new laboratory or instrument started to work."""
        counts = self.counts[series]
        return counts[np.flatnonzero(counts)[0] :] if counts.any() else counts[:0]

    @property
    def empty_days(self) -> int:
        """Days on which nothing arrived anywhere. Usually a file is missing."""
        return int((self.counts[Series(Measure.TESTS)] == 0).sum())


def last_complete_day(connection: Connection, since: datetime | None = None) -> date | None:
    """The newest day that is known in full, or None without any data."""
    moments = (Result.arrived_at, Result.started_at, Result.completed_at)
    query = select(func.greatest(*(func.max(moment) for moment in moments)))
    if since is not None:
        query = query.where(Result.arrived_at >= since)
    found: datetime | None = connection.scalar(query)
    if found is None:
        return None
    last = found.astimezone(UTC)
    return last.date() if last.hour >= LAST_HOUR else last.date() - DAY


# The columns that tell the series of a level apart.
PLACES: dict[Level, tuple[str, ...]] = {
    Level.TOTAL: (),
    Level.LABORATORY: ("laboratory_id",),
    Level.DEPARTMENT: ("department_id",),
    Level.LABORATORY_DEPARTMENT: ("laboratory_id", "department_id"),
    Level.TEST_CATEGORY: ("test_category",),
    Level.LABORATORY_TEST_CATEGORY: ("laboratory_id", "test_category"),
    Level.INSTRUMENT: ("laboratory_id", "department_id", "instrument_id"),
}


def _day_of(moment: Any) -> Any:
    return cast(func.timezone("UTC", moment), Date).label("day")


def load(
    connection: Connection,
    first_day: date,
    last_day: date,
    measures: Collection[Measure] = tuple(Measure),
    levels: Collection[Level] = tuple(Level),
) -> History:
    """Count what arrived between two days, both included."""
    days = (last_day - first_day).days + 1
    since = datetime(first_day.year, first_day.month, first_day.day, tzinfo=UTC)
    period = (since, since + days * DAY)
    counts: defaultdict[Series, Floats] = defaultdict(lambda: np.zeros(days))
    for measure in measures:
        counts[Series(measure)]  # exists even if nothing arrived
        count = _tests if measure is Measure.TESTS else _samples
        for day, series, number in count(connection, *period, levels):
            counts[series][(day - first_day).days] += number
    return History(first_day, last_day, dict(counts))


Counted = Iterable[tuple[date, Series, int]]


def _tests(
    connection: Connection, since: datetime, until: datetime, levels: Collection[Level]
) -> Counted:
    columns: dict[str, Any] = {
        "laboratory_id": DailyTests.laboratory_id,
        "department_id": DailyTests.department_id,
        "instrument_id": DailyTests.instrument_id,
        "test_category": TestDefinition.category.label("test_category"),
    }
    for level in levels:
        places = [columns[name] for name in PLACES[level]]
        query = (
            select(DailyTests.day, func.sum(DailyTests.arrived), *places)
            .join(TestDefinition, TestDefinition.id == DailyTests.test_definition_id)
            .where(DailyTests.day >= since.date(), DailyTests.day < until.date())
            .where(DailyTests.arrived > 0)
            .group_by(DailyTests.day, *places)
        )
        if level is Level.INSTRUMENT:  # A waiting test has none yet.
            query = query.where(DailyTests.instrument_id.is_not(None))
        for day, tests, *place in connection.execute(query):
            named = dict(zip(PLACES[level], place, strict=True))
            yield day, Series(Measure.TESTS, **named), tests


def _samples(
    connection: Connection, since: datetime, until: datetime, levels: Collection[Level]
) -> Counted:
    """A sample may be tested in several departments. It counts once for each of them, and once
    for its laboratory, so the departments can add up to more than the laboratory."""
    if {Level.DEPARTMENT, Level.LABORATORY_DEPARTMENT}.intersection(levels):
        seen = (
            select(
                Result.sample_id,
                _day_of(Result.arrived_at),
                Result.laboratory_id,
                Result.department_id,
            )
            .where(Result.arrived_at >= since, Result.arrived_at < until)
            .distinct()
            .subquery()
        )
        place = (seen.c.day, seen.c.laboratory_id, seen.c.department_id)
        by_department = select(*place, func.count()).group_by(*place)
        for day, laboratory, department, samples in connection.execute(by_department):
            yield day, Series(Measure.SAMPLES, None, department), samples
            yield day, Series(Measure.SAMPLES, laboratory, department), samples
    by_laboratory = (
        select(_day_of(Sample.arrived_at), Sample.laboratory_id, func.count())
        .where(Sample.arrived_at >= since, Sample.arrived_at < until)
        .group_by("day", Sample.laboratory_id)
    )
    for day, laboratory, samples in connection.execute(by_laboratory):
        yield day, Series(Measure.SAMPLES), samples
        yield day, Series(Measure.SAMPLES, laboratory), samples


def load_all(connection: Connection) -> History | None:
    """Everything up to the last complete day, or None if there is not even one."""
    first = connection.scalar(select(func.min(Sample.arrived_at)))
    last = last_complete_day(connection)
    if first is None or last is None or last < first.astimezone(UTC).date():
        return None
    return load(connection, first.astimezone(UTC).date(), last)
