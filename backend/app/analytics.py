"""Operational metrics, calculated from stored results.

A test belongs to the day it arrived for workload, and to the day it ended for everything that
is only known then. docs/API.md defines each metric.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Connection,
    Date,
    Double,
    cast,
    distinct,
    func,
    literal_column,
    null,
    or_,
    select,
    true,
    tuple_,
)
from sqlalchemy.dialects.postgresql import ARRAY, array, distinct_on

from app.core.errors import InvalidQueryError
from app.models import (
    Department,
    IngestionRun,
    Instrument,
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

GROUPS: dict[GroupBy, tuple[Any, Any]] = {
    GroupBy.LABORATORY: (Result.laboratory_id, (Laboratory.id, Laboratory.code)),
    GroupBy.DEPARTMENT: (Result.department_id, (Department.id, Department.name)),
    GroupBy.INSTRUMENT: (Result.instrument_id, (Instrument.id, Instrument.code)),
}


def _in_scope(scope: Scope) -> list[ColumnElement[bool]]:
    """The filters other than time."""
    conditions: list[ColumnElement[bool]] = []
    for wanted, found in (
        (scope.laboratory_id, Result.laboratory_id),
        (scope.department_id, Result.department_id),
        (scope.instrument_id, Result.instrument_id),
    ):
        if wanted is not None:
            conditions.append(found == wanted)
    if scope.test_ids is not None:
        conditions.append(Result.test_definition_id.in_(scope.test_ids))
    return conditions


def _during(scope: Scope, moment: Any) -> list[ColumnElement[bool]]:
    return [moment >= scope.since, moment < scope.until, *_in_scope(scope)]


def _open_at(moment: datetime) -> list[ColumnElement[bool]]:
    """Tests that had arrived but not ended, now or at any earlier moment."""
    return [Result.arrived_at < moment, or_(Result.completed_at >= moment, OPEN)]


def _minutes(start: Any, end: Any) -> Any:
    return cast(func.extract("epoch", end - start), Double) / 60


def _count(connection: Connection, *conditions: ColumnElement[bool]) -> int:
    return connection.scalar(select(func.count()).select_from(Result).where(*conditions)) or 0


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _distribution(row: Any, name: str) -> Distribution:
    mean, points = getattr(row, f"{name}_mean"), getattr(row, f"{name}_points")
    median, p95 = points or (None, None)
    values = {"mean": mean, "median": median, "p95": p95}
    return Distribution(**{k: None if v is None else round(v, 2) for k, v in values.items()})


def _distribution_columns(name: str, value: Any) -> list[Any]:
    points = func.percentile_cont(array([0.5, 0.95])).within_group(value)
    return [func.avg(value).label(f"{name}_mean"), points.label(f"{name}_points")]


TURNAROUND = _minutes(Result.arrived_at, Result.completed_at)


def overview(connection: Connection, scope: Scope) -> Overview:
    finished = connection.execute(
        select(
            func.count().filter(COMPLETED).label("completed"),
            func.count().filter(FAILED).label("failed"),
            func.count(distinct(Result.sample_id)).label("samples"),
        ).where(*_during(scope, Result.completed_at))
    ).one()
    turnaround = connection.execute(
        select(*_distribution_columns("turnaround", TURNAROUND)).where(
            COMPLETED, *_during(scope, Result.completed_at)
        )
    ).one()
    waits = or_(Result.started_at >= scope.until, Result.started_at.is_(None))
    backlog = connection.execute(
        select(
            func.count().filter(waits).label("waiting"),
            func.count().filter(Result.started_at < scope.until).label("running"),
        ).where(*_open_at(scope.until), *_in_scope(scope))
    ).one()
    busy = _busy_minutes(connection, scope)
    instruments = connection.scalar(
        select(func.count()).select_from(Instrument).where(*_instruments_in_scope(scope))
    )
    accepted = _count(connection, *_during(scope, Result.arrived_at))
    # A rejected row does not say reliably which test it was for.
    rejected = None if scope.test_ids is not None else _rejected_in(connection, scope)
    return Overview(
        period=scope.period,
        arrived=accepted,
        completed=finished.completed,
        failed=finished.failed,
        samples_processed=finished.samples,
        completed_per_hour=round(finished.completed / scope.days / 24, 2),
        turnaround_minutes=_distribution(turnaround, "turnaround"),
        backlog=Backlog(
            as_of=scope.until,
            waiting=backlog.waiting if scope.instrument_id is None else None,
            running=backlog.running,
        ),
        utilization=(
            round(sum(busy.values()) / instruments / scope.days / 1440, 4) if instruments else None
        ),
        rejected=rejected,
        acceptance_rate=None if rejected is None else _rate(accepted, accepted + rejected),
    )


# Throughput


def _names(connection: Connection, group_by: GroupBy, scope: Scope) -> dict[int, str]:
    """Every group in scope, so that one without any tests is shown with zeros."""
    _, (key, name) = GROUPS[group_by]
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
    group: Any = null()
    if group_by is not None:
        names = dict(_names(connection, group_by, scope))
        group = GROUPS[group_by][0]
    step = timedelta(hours=1) if interval is Interval.HOUR else timedelta(days=1)
    starts = [scope.since + n * step for n in range((scope.until - scope.since) // step)]
    if (points := len(starts) * len(names)) > MAX_POINTS:
        raise InvalidQueryError(
            "interval",
            f"the answer would have {points:,} points, and the limit is {MAX_POINTS:,}. Use a"
            " shorter period, a longer interval or no group_by",
        )

    def per_interval(moment: Any, *counts: Any) -> dict[Any, Any]:
        # The interval is written into the statement, because PostgreSQL would not see that two
        # bound parameters in SELECT and GROUP BY are the same.
        start = func.date_trunc(literal_column(f"'{interval.value}'"), moment)
        query = select(group.label("place"), start.label("start"), *counts)
        rows = connection.execute(query.where(*_during(scope, moment)).group_by("place", "start"))
        return {(row.place, row.start): row for row in rows}

    arrived = per_interval(Result.arrived_at, func.count().label("tests"))
    ended = per_interval(
        Result.completed_at,
        func.count().filter(COMPLETED).label("completed"),
        func.count().filter(FAILED).label("failed"),
    )
    with_backlog = scope.instrument_id is None and group_by is not GroupBy.INSTRUMENT
    backlog: dict[Any, int] = {}
    if with_backlog:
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
            came, went = arrived.get((key, start)), ended.get((key, start))
            new = came.tests if came else 0
            completed, failed = (went.completed, went.failed) if went else (0, 0)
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


# Turnaround


def turnaround_times(connection: Connection, scope: Scope, group_by: GroupBy) -> TurnaroundTimes:
    names = _names(connection, group_by, scope)
    group = GROUPS[group_by][0]
    completed = [COMPLETED, *_during(scope, Result.completed_at)]
    rows = connection.execute(
        select(
            group.label("place"),
            func.count().label("tests"),
            *_distribution_columns("turnaround", TURNAROUND),
            *_distribution_columns("waiting", _minutes(Result.arrived_at, Result.started_at)),
            *_distribution_columns("processing", _minutes(Result.started_at, Result.completed_at)),
        )
        .where(*completed)
        .group_by(func.grouping_sets(tuple_(), tuple_(group)))
    ).all()
    found = {row.place: row for row in rows}

    def describe(key: int | None, name: str | None) -> TurnaroundGroup:
        row = found.get(key)
        nothing = Distribution(mean=None, median=None, p95=None)
        return TurnaroundGroup(
            group=name,
            tests=row.tests if row else 0,
            turnaround_minutes=_distribution(row, "turnaround") if row else nothing,
            waiting_minutes=_distribution(row, "waiting") if row else nothing,
            processing_minutes=_distribution(row, "processing") if row else nothing,
        )

    position = func.width_bucket(TURNAROUND, cast(array(BINS), ARRAY(Double)))
    counts = connection.execute(select(position, func.count()).where(*completed).group_by(position))
    bins = {row[0]: row[1] for row in counts}
    return TurnaroundTimes(
        period=scope.period,
        overall=describe(None, None),
        groups=[describe(key, name) for key, name in names.items()],
        histogram=[
            TurnaroundBin(from_minutes=low, to_minutes=high, tests=bins.get(n, 0))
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


def _busy_minutes(
    connection: Connection, scope: Scope, instruments: list[int] | None = None
) -> dict[int, float]:
    """Time with at least one test running, by instrument.

    An instrument can run several tests at once, so their durations cannot be added up. Their
    time ranges are merged instead, after cutting them to the period. A test that is still
    running is left out, because how long it will take is not known.
    """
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
    if instruments is not None:
        merged = merged.where(Result.instrument_id.in_(instruments))
    parts = merged.subquery()
    part = func.unnest(parts.c.runs).table_valued("run").render_derived()
    minutes = func.sum(_minutes(func.lower(part.c.run), func.upper(part.c.run)))
    query = (
        select(parts.c.instrument_id, minutes)
        .join_from(parts, part, true())
        .group_by(parts.c.instrument_id)
    )
    return {row[0]: row[1] for row in connection.execute(query)}


def utilization(connection: Connection, scope: Scope, limit: int, after: int | None) -> Utilization:
    rows, next_after = instrument_page(connection, _instruments_in_scope(scope), limit, after)
    ids = [row.id for row in rows]
    busy = _busy_minutes(connection, scope, ids)
    counts = {
        row.instrument_id: row
        for row in connection.execute(
            select(
                Result.instrument_id,
                func.count().filter(COMPLETED).label("completed"),
                func.count().filter(FAILED).label("failed"),
            )
            .where(Result.instrument_id.in_(ids), *_during(scope, Result.completed_at))
            .group_by(Result.instrument_id)
        )
    }
    items = []
    for row in rows:
        count = counts.get(row.id)
        completed, failed = (count.completed, count.failed) if count else (0, 0)
        minutes = busy.get(row.id, 0.0)
        items.append(
            InstrumentUtilization(
                instrument=row.code,
                laboratory=row.laboratory,
                department=row.department,
                busy_minutes=round(minutes, 1),
                utilization=round(minutes / scope.days / 1440, 4),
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


def _deciding_runs() -> Any:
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
        RejectedRecord.ingestion_run_id.in_(_deciding_runs()),
        *(found == wanted for found, wanted in _rejection_filters(scope)),
    ]


def _rejected_in(connection: Connection, scope: Scope) -> int:
    query = select(func.count()).select_from(RejectedRecord).where(*_rejected(scope))
    return connection.scalar(query) or 0


def data_quality(connection: Connection, scope: Scope) -> DataQuality:
    def by_day(moment: Any) -> Any:
        return cast(moment, Date).label("day")

    per_day = connection.execute(
        select(by_day(Result.arrived_at), func.count())
        .where(*_during(scope, Result.arrived_at))
        .group_by("day")
    )
    accepted = {row[0]: row[1] for row in per_day}
    rejected: Counter[Any] = Counter()
    reasons: Counter[str] = Counter()
    for day, reason, count in connection.execute(
        select(by_day(RejectedRecord.occurred_at), RejectedRecord.reason, func.count())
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
            RejectedRecord.ingestion_run_id.in_(_deciding_runs()),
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
