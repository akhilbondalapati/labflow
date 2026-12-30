"""Stored workload forecasts, next to what really happened."""

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import Connection, Row, select

from app.api.dependencies import (
    Database,
    ForecastGroupBy,
    ForecastQuery,
    department_id,
    instrument_id,
    laboratory_id,
    midnight,
    test_category_ids,
)
from app.core.errors import InvalidQueryError
from app.forecasting.config import HORIZON
from app.forecasting.history import History, Level, Series, last_complete_day, load
from app.models import (
    Department,
    ForecastRun,
    ForecastSeries,
    Instrument,
    Laboratory,
    Measure,
    ModelVersion,
    WorkloadForecast,
)
from app.schemas.forecasts import (
    Accuracy,
    ForecastDay,
    ForecastEvaluation,
    ForecastRunInfo,
    Forecasts,
    ForecastSeriesItem,
    ForecastStatus,
    LevelAccuracy,
)

router = APIRouter(prefix="/forecasts", tags=["forecasts"])

SCOPE = {
    ForecastGroupBy.LABORATORY: ForecastSeries.laboratory_id,
    ForecastGroupBy.DEPARTMENT: ForecastSeries.department_id,
    ForecastGroupBy.INSTRUMENT: ForecastSeries.instrument_id,
    ForecastGroupBy.TEST_CATEGORY: ForecastSeries.test_category,
}
NAMES: dict[ForecastGroupBy, Any] = {
    ForecastGroupBy.LABORATORY: Laboratory.code,
    ForecastGroupBy.DEPARTMENT: Department.name,
    ForecastGroupBy.INSTRUMENT: Instrument.code,
    ForecastGroupBy.TEST_CATEGORY: ForecastSeries.test_category,
}


def _latest_run(connection: Connection) -> Row[Any] | None:
    return connection.execute(
        select(ForecastRun.__table__, ModelVersion.name, ModelVersion.version,
               ModelVersion.parameters)
        .join(ModelVersion, ModelVersion.id == ForecastRun.model_version_id)
        .order_by(ForecastRun.id.desc())
        .limit(1)
    ).one_or_none()  # fmt: skip


def _info(run: Row[Any]) -> ForecastRunInfo:
    return ForecastRunInfo(
        model=run.name,
        version=run.version,
        generated_at=run.generated_at,
        trained_from=run.trained_from,
        trained_to=run.trained_to,
        coverage=run.coverage,
        required_history_days=run.parameters["min_history_days"],
    )


def _wanted(query: ForecastQuery, chosen: dict[ForecastGroupBy, Any]) -> tuple[Level, list[Any]]:
    """One level and conditions for its series. Others would count the same tests again."""
    used = {key for key, value in chosen.items() if value is not None or key == query.group_by}
    # An instrument belongs to one laboratory and department, which its series names as well.
    place = {ForecastGroupBy.LABORATORY, ForecastGroupBy.DEPARTMENT}
    by_instrument = ForecastGroupBy.INSTRUMENT in used
    parts = {ForecastGroupBy.INSTRUMENT} | (used - place) if by_instrument else used
    names = [key.value for key in ForecastGroupBy if key in parts]
    level = "_".join(names) or Level.TOTAL
    offered = set(Level)
    if query.measure is Measure.SAMPLES:
        offered -= {Level.TEST_CATEGORY, Level.LABORATORY_TEST_CATEGORY, Level.INSTRUMENT}
    if level not in offered:
        raise InvalidQueryError(
            "measure" if level in set(Level) else "test_category",
            f"there are no forecasts of {query.measure} by "
            + " and ".join(name.replace("_", " ") for name in names),
        )
    conditions: list[Any] = [ForecastSeries.measure == query.measure]
    for key, column in SCOPE.items():
        if chosen[key] is not None:
            conditions.append(column == chosen[key])
        elif key in used:
            conditions.append(column.is_not(None))
        elif not (by_instrument and key in place):
            conditions.append(column.is_(None))
    return Level(level), conditions


def _check_place(connection: Connection, chosen: dict[ForecastGroupBy, Any]) -> None:
    """An instrument elsewhere has no forecast here, which would look like missing history."""
    if chosen[ForecastGroupBy.INSTRUMENT] is None:
        return
    home = connection.execute(
        select(Instrument.laboratory_id, Instrument.department_id).where(
            Instrument.id == chosen[ForecastGroupBy.INSTRUMENT]
        )
    ).one()
    for key, actual in zip(
        (ForecastGroupBy.LABORATORY, ForecastGroupBy.DEPARTMENT), home, strict=True
    ):
        if chosen[key] not in (None, actual):
            raise InvalidQueryError("instrument", f"is not in this {key.value}")


@router.get("")
def get_forecasts(connection: Database, query: Annotated[ForecastQuery, Query()]) -> Forecasts:
    """The next seven days, and how the forecasts of the last four weeks turned out."""
    if query.test_category is not None:
        test_category_ids(connection, query.test_category)
    chosen = {
        ForecastGroupBy.LABORATORY: laboratory_id(connection, query.laboratory),
        ForecastGroupBy.DEPARTMENT: department_id(connection, query.department),
        ForecastGroupBy.INSTRUMENT: instrument_id(connection, query.instrument),
        ForecastGroupBy.TEST_CATEGORY: query.test_category,
    }
    level, conditions = _wanted(query, chosen)
    _check_place(connection, chosen)
    run = _latest_run(connection)
    if run is None:
        return Forecasts(measure=query.measure, run=None, series=[])

    label = NAMES[query.group_by] if query.group_by else None
    columns = [ForecastSeries.__table__, *([] if label is None else [label.label("label")])]
    rows = connection.execute(
        select(*columns)
        .select_from(ForecastSeries)
        .outerjoin(Laboratory, Laboratory.id == ForecastSeries.laboratory_id)
        .outerjoin(Department, Department.id == ForecastSeries.department_id)
        .outerjoin(Instrument, Instrument.id == ForecastSeries.instrument_id)
        .where(ForecastSeries.run_id == run.id, *conditions)
        .order_by(SCOPE[query.group_by] if query.group_by else ForecastSeries.id)
    ).all()
    days: dict[int, list[Row[Any]]] = {row.id: [] for row in rows}
    for day in connection.execute(
        select(WorkloadForecast.__table__)
        .where(WorkloadForecast.series_id.in_(days))
        .order_by(WorkloadForecast.target_date)
    ):
        days[day.series_id].append(day)

    everything = [day for found in days.values() for day in found]
    history = _what_happened(connection, query.measure, level, run.trained_to, everything)
    series = [_item(row, days[row.id], history, run.trained_to, query) for row in rows]
    if not series and query.group_by is None:
        # A known place that never had any work, such as a new instrument.
        series = [
            ForecastSeriesItem(
                group=None, status=ForecastStatus.INSUFFICIENT_HISTORY, history_days=0,
                accuracy=None, past=[], forecast=[],
            )
        ]  # fmt: skip
    return Forecasts(measure=query.measure, run=_info(run), series=series)


def _what_happened(
    connection: Connection,
    measure: Measure,
    level: Level,
    trained_to: date,
    days: list[Row[Any]],
) -> History | None:
    """Counted now, not when the forecast was made, so that files which came later are included."""
    if not days:
        return None
    first = min(day.target_date for day in days)
    last = last_complete_day(connection, since=midnight(trained_to)) or trained_to
    last = min(max(last, trained_to), trained_to + timedelta(days=HORIZON))
    return load(connection, first, last, (measure,), (level,))


def _item(
    row: Row[Any],
    days: list[Row[Any]],
    history: History | None,
    trained_to: date,
    query: ForecastQuery,
) -> ForecastSeriesItem:
    counts = None
    if history is not None:
        key = Series(
            Measure(row.measure), row.laboratory_id, row.department_id, row.instrument_id,
            row.test_category,
        )  # fmt: skip
        counts = history.counts.get(key)

    def actual(day: date) -> int | None:
        if history is None or day > history.last_day:
            return None
        return 0 if counts is None else int(counts[(day - history.first_day).days])

    points = [
        ForecastDay(
            date=day.target_date, predicted=round(day.predicted, 1), lower=day.lower,
            upper=day.upper, actual=actual(day.target_date),
        )
        for day in days
    ]  # fmt: skip
    return ForecastSeriesItem(
        group=row.label if query.group_by else None,
        status=ForecastStatus.READY if days else ForecastStatus.INSUFFICIENT_HISTORY,
        history_days=row.history_days,
        accuracy=None if row.metrics is None else Accuracy(**row.metrics),
        past=[point for point in points if point.date <= trained_to],
        forecast=[point for point in points if point.date > trained_to],
    )


@router.get("/evaluation")
def get_forecast_evaluation(connection: Database) -> ForecastEvaluation:
    """How accurate the method was on all past days, for each kind of place."""
    run = _latest_run(connection)
    if run is None:
        return ForecastEvaluation(run=None, levels=[])
    return ForecastEvaluation(
        run=_info(run),
        levels=[
            LevelAccuracy(measure=measure, level=level, **run.metrics[measure][level])
            for measure in Measure
            for level in Level
            if level in run.metrics[measure]
        ],
    )
