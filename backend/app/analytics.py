"""Operational metrics, calculated from stored results.

A test belongs to the day it arrived for workload, and to the day it ended for everything that
is only known then. docs/API.md defines each metric.

Counts come from the totals per day. Percentiles, samples and hours need the results themselves.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import (
    ColumnElement,
    Connection,
    Date,
    LargeBinary,
    cast,
    func,
    literal,
    literal_column,
    null,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import distinct_on

from app.core.errors import InvalidQueryError
from app.models import (
    DailyTests,
    Department,
    IngestionRun,
    Instrument,
    InstrumentDay,
    Laboratory,
    RejectedRecord,
    RunStatus,
    TestDefinition,
)
from app.models import TestResult as Result
from app.models.results import ProcessingStatus
from app.schemas.analytics import (
    Backlog,
    DailyQuality,
    DataQuality,
    Distribution,
    InstrumentUtilization,
    Overview,
    RejectionReason,
    Throughput,
    ThroughputPoint,
    ThroughputSeries,
    TurnaroundBin,
    TurnaroundGroup,
    TurnaroundTimes,
    Utilization,
)
from app.schemas.common import Period

MAX_POINTS = 5_000

Seconds = NDArray[np.float64]


class Interval(StrEnum):
    HOUR = "hour"
    DAY = "day"


class GroupBy(StrEnum):
    LABORATORY = "laboratory"
    DEPARTMENT = "department"
    INSTRUMENT = "instrument"


@dataclass(frozen=True, slots=True)
class Scope:
    """A validated query: moments instead of days, ids instead of codes."""

    since: datetime
    until: datetime  # excluded
    laboratory_id: int | None = None
    department_id: int | None = None
    instrument_id: int | None = None
    test_ids: tuple[int, ...] | None = None

    @property
    def period(self) -> Period:
        last = self.until - timedelta(days=1)
        return Period(start_date=self.since.date(), end_date=last.date())

    @property
    def days(self) -> int:
        return (self.until - self.since).days


COMPLETED = Result.status == ProcessingStatus.COMPLETED
FAILED = Result.status == ProcessingStatus.FAILED
OPEN = Result.status.in_([ProcessingStatus.QUEUED, ProcessingStatus.IN_PROGRESS])

# Most tests take less than 15 minutes and a few take hours, so the bins widen.
BINS = (0, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 360)

NAMES: dict[GroupBy, tuple[Any, Any]] = {
    GroupBy.LABORATORY: (Laboratory.id, Laboratory.code),
    GroupBy.DEPARTMENT: (Department.id, Department.name),
    GroupBy.INSTRUMENT: (Instrument.id, Instrument.code),
}

# Both have a column for each filter and group.
Source = type[Result] | type[DailyTests]


def _group(source: Source, group_by: GroupBy) -> Any:
    return getattr(source, f"{group_by}_id")


def _in_scope(scope: Scope, source: Source = Result) -> list[ColumnElement[bool]]:
    """The filters other than time."""
    conditions: list[ColumnElement[bool]] = []
    for wanted, found in (
        (scope.laboratory_id, source.laboratory_id),
        (scope.department_id, source.department_id),
        (scope.instrument_id, source.instrument_id),
    ):
        if wanted is not None:
            conditions.append(found == wanted)
    if scope.test_ids is not None:
        conditions.append(source.test_definition_id.in_(scope.test_ids))
    return conditions


def _on_days(scope: Scope) -> list[ColumnElement[bool]]:
    """The totals of the period. A period always consists of whole days."""
    day = DailyTests.day
    return [day >= scope.since.date(), day < scope.until.date(), *_in_scope(scope, DailyTests)]


def _total(column: Any) -> Any:
    return func.coalesce(func.sum(column), 0)


def _during(scope: Scope, moment: Any) -> list[ColumnElement[bool]]:
    return [moment >= scope.since, moment < scope.until, *_in_scope(scope)]


def _open_at(moment: datetime) -> list[ColumnElement[bool]]:
    """Tests that had arrived but not ended, now or at any earlier moment."""
    return [Result.arrived_at < moment, or_(Result.completed_at >= moment, OPEN)]


def _seconds(duration: Any) -> Any:
    # date_part gives a float. extract gives a numeric, which takes several times longer.
    return func.date_part("epoch", duration)


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _joined(number: Any) -> Any:
    """The numbers of all tests of a group in one value, eight bytes each.

    Sorting them in PostgreSQL, for percentiles or to find duplicates, takes most of the time of
    such a question. Fetching a row for each would be slower still. This is quick to fetch, and
    NumPy does the rest in a few milliseconds.
    """
    return func.string_agg(number, literal(b""), type_=LargeBinary)


def _packed(*durations: Any) -> Any:
    of_one_test: Any
    of_one_test, *others = (
        func.float8send(_seconds(duration), type_=LargeBinary) for duration in durations
    )
    for other in others:
        of_one_test = of_one_test.concat(other)
    return _joined(of_one_test)


def _unpacked(value: bytes | None, durations: int = 1) -> Seconds:
    """One row for each duration, one column for each test."""
    numbers = np.frombuffer(value or b"", dtype=">f8").astype(np.float64)
    return numbers.reshape(-1, durations).T


TURNAROUND = Result.completed_at - Result.arrived_at
WAITING = Result.started_at - Result.arrived_at


def _distribution(seconds: Seconds) -> Distribution:
    if not seconds.size:
        return Distribution(mean=None, median=None, p95=None)
    # The same interpolation as PostgreSQL's percentile_cont.
    median, p95 = np.percentile(seconds, [50, 95])
    return Distribution(
        mean=round(float(seconds.mean()) / 60, 2),
        median=round(float(median) / 60, 2),
        p95=round(float(p95) / 60, 2),
    )


def overview(connection: Connection, scope: Scope) -> Overview:
    arrived, completed, failed = connection.execute(
        select(
            _total(DailyTests.arrived), _total(DailyTests.completed), _total(DailyTests.failed)
        ).where(*_on_days(scope))
    ).one()
    finished = connection.execute(
        select(
            _joined(func.int8send(Result.sample_id, type_=LargeBinary)).label("samples"),
            _packed(TURNAROUND).filter(COMPLETED).label("turnaround"),
        ).where(*_during(scope, Result.completed_at))
    ).one()
    waits = or_(Result.started_at >= scope.until, Result.started_at.is_(None))
    backlog = connection.execute(
        select(
            func.count().filter(waits).label("waiting"),
            func.count().filter(Result.started_at < scope.until).label("running"),
        ).where(*_open_at(scope.until), *_in_scope(scope))
    ).one()
    busy = _busy_seconds(connection, scope)
    instruments = connection.scalar(
        select(func.count()).select_from(Instrument).where(*_instruments_in_scope(scope))
    )
    # A rejected row does not say reliably which test it was for.
    rejected = None if scope.test_ids is not None else _rejected_in(connection, scope)
    return Overview(
        period=scope.period,
        arrived=arrived,
        completed=completed,
        failed=failed,
        samples_processed=np.unique(np.frombuffer(finished.samples or b"", dtype=">i8")).size,
        completed_per_hour=round(completed / scope.days / 24, 2),
        turnaround_minutes=_distribution(_unpacked(finished.turnaround)[0]),
        backlog=Backlog(
            as_of=scope.until,
            waiting=backlog.waiting if scope.instrument_id is None else None,
            running=backlog.running,
        ),
        utilization=(
            round(sum(busy.values()) / instruments / scope.days / 86400, 4) if instruments else None
        ),
        rejected=rejected,
        acceptance_rate=None if rejected is None else _rate(arrived, arrived + rejected),
    )


# Throughput


def _names(connection: Connection, group_by: GroupBy, scope: Scope) -> dict[int, str]:
    """Every group in scope, so that one without any tests is shown with zeros."""
    key, name = NAMES[group_by]
    query = select(key, name).order_by(key)
    if group_by is GroupBy.INSTRUMENT:
        query = query.where(*_instruments_in_scope(scope))
    elif group_by is GroupBy.LABORATORY and scope.laboratory_id is not None:
        query = query.where(key == scope.laboratory_id)
    elif group_by is GroupBy.DEPARTMENT and scope.department_id is not None:
        query = query.where(key == scope.department_id)
    return {row[0]: row[1] for row in connection.execute(query)}


def throughput(
    connection: Connection, scope: Scope, interval: Interval, group_by: GroupBy | None
) -> Throughput:
    names: dict[Any, str | None] = {None: None}
    if group_by is not None:
        names = dict(_names(connection, group_by, scope))
    step = timedelta(hours=1) if interval is Interval.HOUR else timedelta(days=1)
    starts = [scope.since + n * step for n in range((scope.until - scope.since) // step)]
    if (points := len(starts) * len(names)) > MAX_POINTS:
        raise InvalidQueryError(
            "interval",
            f"the answer would have {points:,} points, and the limit is {MAX_POINTS:,}. Use a"
            " shorter period, a longer interval or no group_by",
        )

    if interval is Interval.DAY:
        flow = _daily_flow(connection, scope, group_by)
    else:
        flow = _hourly_flow(connection, scope, group_by)
    with_backlog = scope.instrument_id is None and group_by is not GroupBy.INSTRUMENT
    backlog: dict[Any, int] = {}
    if with_backlog:
        group = null() if group_by is None else _group(Result, group_by)
        query = select(group.label("place"), func.count().label("tests"))
        rows = connection.execute(
            query.where(*_open_at(scope.since), *_in_scope(scope)).group_by("place")
        )
        backlog = {row.place: row.tests for row in rows}

    series = []
    for key, name in names.items():
        waiting = backlog.get(key, 0)
        points_of_group = []
        for start in starts:
            new, completed, failed = flow.get((key, start), (0, 0, 0))
            waiting += new - completed - failed
            points_of_group.append(
                ThroughputPoint(
                    start=start,
                    arrived=new,
                    completed=completed,
                    failed=failed,
                    backlog=waiting if with_backlog else None,
                )
            )
        series.append(ThroughputSeries(group=name, points=points_of_group))
    return Throughput(period=scope.period, series=series)


# Arrived, completed and failed tests, by group and start of the interval.
Flow = dict[tuple[int | None, datetime], tuple[int, int, int]]


def _daily_flow(connection: Connection, scope: Scope, group_by: GroupBy | None) -> Flow:
    group = null() if group_by is None else _group(DailyTests, group_by)
    rows = connection.execute(
        select(
            group.label("place"),
            DailyTests.day,
            func.sum(DailyTests.arrived),
            func.sum(DailyTests.completed),
            func.sum(DailyTests.failed),
        )
        .where(*_on_days(scope))
        .group_by("place", DailyTests.day)
    )
    return {
        (place, datetime.combine(day, time(), UTC)): (arrived, completed, failed)
        for place, day, arrived, completed, failed in rows
    }


def _hourly_flow(connection: Connection, scope: Scope, group_by: GroupBy | None) -> Flow:
    group = null() if group_by is None else _group(Result, group_by)

    def per_hour(moment: Any, *counts: Any) -> dict[Any, Any]:
        start = func.date_trunc(literal_column("'hour'"), moment).label("start")
        rows = connection.execute(
            select(group.label("place"), start, *counts)
            .where(*_during(scope, moment))
            .group_by("place", "start")
        )
        return {(place, start): tuple(numbers) for place, start, *numbers in rows}

    arrived = per_hour(Result.arrived_at, func.count())
    ended = per_hour(
        Result.completed_at, func.count().filter(COMPLETED), func.count().filter(FAILED)
    )
    return {
        key: (*arrived.get(key, (0,)), *ended.get(key, (0, 0))) for key in arrived.keys() | ended
    }


# Turnaround


def turnaround_times(connection: Connection, scope: Scope, group_by: GroupBy) -> TurnaroundTimes:
    names = _names(connection, group_by, scope)
    rows = connection.execute(
        select(
            _group(Result, group_by).label("place"),
            _packed(TURNAROUND, WAITING).label("seconds"),
        )
        .where(COMPLETED, *_during(scope, Result.completed_at))
        .group_by("place")
    )
    found = {row.place: _unpacked(row.seconds, 2) for row in rows}
    nothing = _unpacked(None, 2)
    everything = np.concatenate([nothing, *found.values()], axis=1)

    def describe(name: str | None, seconds: Seconds) -> TurnaroundGroup:
        turnaround, waiting = seconds
        return TurnaroundGroup(
            group=name,
            tests=turnaround.size,
            turnaround_minutes=_distribution(turnaround),
            waiting_minutes=_distribution(waiting),
            processing_minutes=_distribution(turnaround - waiting),
        )

    edges = [minutes * 60 for minutes in BINS]
    bins = np.bincount(np.searchsorted(edges, everything[0], side="right"), minlength=len(BINS) + 1)
    return TurnaroundTimes(
        period=scope.period,
        overall=describe(None, everything),
        groups=[describe(name, found.get(key, nothing)) for key, name in names.items()],
        histogram=[
            TurnaroundBin(from_minutes=low, to_minutes=high, tests=int(bins[n]))
            for n, (low, high) in enumerate(zip(BINS, (*BINS[1:], None), strict=True), 1)
        ],
    )


# Utilization


def _instruments_in_scope(scope: Scope) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    for wanted, found in (
        (scope.laboratory_id, Instrument.laboratory_id),
        (scope.department_id, Instrument.department_id),
        (scope.instrument_id, Instrument.id),
    ):
        if wanted is not None:
            conditions.append(found == wanted)
    if scope.test_ids is not None:  # Only instruments that can run these tests.
        offered = select(TestDefinition.department_id).where(TestDefinition.id.in_(scope.test_ids))
        conditions.append(Instrument.department_id.in_(offered))
    return conditions


def _busy_seconds(connection: Connection, scope: Scope) -> dict[int, float]:
    """Time with at least one test running, by instrument.

    An instrument can run several tests at once, so their durations cannot be added up. Their
    time ranges are merged instead, after cutting them to the period. A test that is still
    running is left out, because how long it will take is not known.
    """
    if scope.test_ids is None:
        day = InstrumentDay.day
        query = (
            select(InstrumentDay.instrument_id, func.sum(InstrumentDay.busy_seconds))
            .join(Instrument, Instrument.id == InstrumentDay.instrument_id)
            .where(
                day >= scope.since.date(), day < scope.until.date(), *_instruments_in_scope(scope)
            )
            .group_by(InstrumentDay.instrument_id)
        )
        return {row[0]: row[1] for row in connection.execute(query)}

    # The totals per day know when an instrument was busy, but not with which tests.
    run = func.tstzrange(
        func.greatest(Result.started_at, scope.since), func.least(Result.completed_at, scope.until)
    )
    merged = (
        select(Result.instrument_id, func.range_agg(run).label("runs"))
        # arrived_at follows from started_at. It is repeated for the sake of the BRIN index.
        .where(
            Result.completed_at > scope.since,
            Result.started_at < scope.until,
            Result.arrived_at < scope.until,
            *_in_scope(scope),
        )
        .group_by(Result.instrument_id)
    )
    parts = merged.subquery()
    part = func.unnest(parts.c.runs).table_valued("run").render_derived()
    # Adding up intervals is exact. The sum of floats would depend on the order of the rows.
    duration = _seconds(func.sum(func.upper(part.c.run) - func.lower(part.c.run)))
    query = (
        select(parts.c.instrument_id, duration)
        .join_from(parts, part, true())
        .group_by(parts.c.instrument_id)
    )
    return {row[0]: row[1] for row in connection.execute(query)}


def utilization(connection: Connection, scope: Scope, limit: int, after: int | None) -> Utilization:
    rows, next_after = instrument_page(connection, _instruments_in_scope(scope), limit, after)
    busy = _busy_seconds(connection, scope)
    ended = connection.execute(
        select(
            DailyTests.instrument_id, func.sum(DailyTests.completed), func.sum(DailyTests.failed)
        )
        .where(DailyTests.instrument_id.in_([row.id for row in rows]), *_on_days(scope))
        .group_by(DailyTests.instrument_id)
    )
    counts = {instrument: (completed, failed) for instrument, completed, failed in ended}
    items = []
    for row in rows:
        completed, failed = counts.get(row.id, (0, 0))
        seconds = busy.get(row.id, 0.0)
        items.append(
            InstrumentUtilization(
                instrument=row.code,
                laboratory=row.laboratory,
                department=row.department,
                busy_minutes=round(seconds / 60, 1),
                utilization=round(seconds / scope.days / 86400, 4),
                completed=completed,
                failed=failed,
                error_rate=_rate(failed, completed + failed),
            )
        )
    return Utilization(period=scope.period, items=items, next_after=next_after)


def instrument_page(
    connection: Connection, conditions: list[ColumnElement[bool]], limit: int, after: int | None
) -> tuple[list[Any], int | None]:
    query = (
        select(
            Instrument.id,
            Instrument.code,
            Laboratory.code.label("laboratory"),
            Department.name.label("department"),
        )
        .join_from(Instrument, Laboratory, Laboratory.id == Instrument.laboratory_id)
        .join(Department, Department.id == Instrument.department_id)
        .where(*conditions)
        .order_by(Instrument.id)
        .limit(limit + 1)  # One more shows whether there is another page.
    )
    if after is not None:
        query = query.where(Instrument.id > after)
    rows = list(connection.execute(query))
    return rows[:limit], rows[limit - 1].id if len(rows) > limit else None


# Data quality


def deciding_runs() -> Any:
    """The run that has the last word on each file.

    A file that is ingested again with --again quarantines its bad rows a second time, and may
    accept some that were rejected before. An unfinished repetition does not count yet.
    """
    return (
        select(IngestionRun.id)
        .ext(distinct_on(IngestionRun.source_sha256, IngestionRun.source_format))
        .order_by(
            IngestionRun.source_sha256,
            IngestionRun.source_format,
            (IngestionRun.status == RunStatus.SUCCEEDED).desc(),
            IngestionRun.id.desc(),
        )
    )


def _rejection_filters(scope: Scope) -> list[tuple[Any, int]]:
    return [
        (found, wanted)
        for found, wanted in (
            (RejectedRecord.laboratory_id, scope.laboratory_id),
            (RejectedRecord.department_id, scope.department_id),
            (RejectedRecord.instrument_id, scope.instrument_id),
        )
        if wanted is not None
    ]


def _rejected(scope: Scope) -> list[ColumnElement[bool]]:
    return [
        RejectedRecord.occurred_at >= scope.since,
        RejectedRecord.occurred_at < scope.until,
        RejectedRecord.ingestion_run_id.in_(deciding_runs()),
        *(found == wanted for found, wanted in _rejection_filters(scope)),
    ]


def _rejected_in(connection: Connection, scope: Scope) -> int:
    query = select(func.count()).select_from(RejectedRecord).where(*_rejected(scope))
    return connection.scalar(query) or 0


def data_quality(connection: Connection, scope: Scope) -> DataQuality:
    flow = _daily_flow(connection, scope, None)
    accepted = {start.date(): arrived for (_, start), (arrived, _, _) in flow.items()}
    rejected: Counter[Any] = Counter()
    reasons: Counter[str] = Counter()
    for day, reason, count in connection.execute(
        select(
            cast(RejectedRecord.occurred_at, Date).label("day"), RejectedRecord.reason, func.count()
        )
        .where(*_rejected(scope))
        .group_by("day", RejectedRecord.reason)
    ):
        rejected[day] += count
        reasons[reason] += count

    filters = _rejection_filters(scope)
    unknown = [RejectedRecord.occurred_at.is_(None), *(found.is_(None) for found, _ in filters)]
    in_period = (RejectedRecord.occurred_at >= scope.since) & (
        RejectedRecord.occurred_at < scope.until
    )
    unattributed = connection.scalar(
        select(func.count())
        .select_from(RejectedRecord)
        .where(
            or_(*unknown),
            or_(RejectedRecord.occurred_at.is_(None), in_period),
            *(or_(found.is_(None), found == wanted) for found, wanted in filters),
            RejectedRecord.ingestion_run_id.in_(deciding_runs()),
        )
    )
    total, refused = sum(accepted.values()), sum(rejected.values())
    days = [scope.since.date() + timedelta(days=n) for n in range(scope.days)]
    return DataQuality(
        period=scope.period,
        accepted=total,
        rejected=refused,
        acceptance_rate=_rate(total, total + refused),
        reasons=[RejectionReason(reason=r, rejected=n) for r, n in reasons.most_common()],
        daily=[
            DailyQuality(day=day, accepted=accepted.get(day, 0), rejected=rejected[day])
            for day in days
        ],
        unattributed=unattributed or 0,
    )
