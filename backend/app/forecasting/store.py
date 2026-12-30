"""Forecasts every series, measures the method on past days and stores both."""

import hashlib
import logging
import time
from collections import defaultdict
from dataclasses import astuple, dataclass, field
from datetime import date
from functools import partial
from typing import Any

import numpy as np
from sqlalchemy import Connection, Engine, func, insert, select
from sqlalchemy.dialects.postgresql import insert as upsert

from app.forecasting.backtest import Errors, compare, total, walk_forward
from app.forecasting.config import HORIZON, WEEK, ForecastConfig
from app.forecasting.history import DAY, History, Level, Series, load_all
from app.forecasting.model import NAME, VERSION, seasonal_naive, weekday_smoothing
from app.models import ForecastRun, ForecastSeries, Measure, ModelVersion, WorkloadForecast

logger = logging.getLogger("labflow.forecasting")

PURPOSE = "forecasting"
FORECAST_LOCK = 727_004  # anomaly detection uses 727003
SHOWN_WEEKS = 4  # past weeks that are stored next to the forecast


class ForecastBusyError(Exception):
    """Another process is forecasting. Two at once would store the same run twice."""


@dataclass
class ForecastSummary:
    version: str
    trained_from: date | None = None  # None if there is no complete day of data
    trained_to: date | None = None
    stored: bool = False  # False if nothing changed since the last run
    series: int = 0
    too_short: int = 0
    empty_days: int = 0
    metrics: dict[str, dict[str, Any]] = field(default_factory=dict)
    seconds: float = 0.0


@dataclass(frozen=True)
class Prediction:
    target_date: date
    predicted: float
    lower: float
    upper: float


@dataclass(frozen=True)
class SeriesForecast:
    series: Series
    history_days: int
    days: list[Prediction]  # empty if the history is too short
    errors: Errors


def version_of(config: ForecastConfig) -> str:
    """Different settings give different forecasts, so they count as another version."""
    return f"{VERSION}-{hashlib.sha256(config.model_dump_json().encode()).hexdigest()[:8]}"


def forecast_series(history: History, series: Series, config: ForecastConfig) -> SeriesForecast:
    counts = history.since_first_seen(series)
    days = len(counts)
    if days < config.min_history_days:
        return SeriesForecast(series, days, [], Errors())
    past = walk_forward(counts, partial(weekday_smoothing, config=config))
    limits = {
        origin: past.interval(origin, config) for origin in range(config.min_history_days, days + 1)
    }

    def errors_at(origin: int) -> Errors:
        actual = counts[origin : origin + HORIZON]
        naive = seasonal_naive(counts[:origin])
        return compare(actual, past.at(origin), limits[origin], naive)

    first_day = history.last_day - (days - 1) * DAY
    # One forecast a week, so that every past day has exactly one.
    shown = [days - weeks * WEEK for weeks in range(SHOWN_WEEKS, -1, -1)]
    predictions = [
        Prediction(first_day + (origin + ahead) * DAY, *map(float, numbers))
        for origin in shown
        if origin in limits
        for ahead, numbers in enumerate(zip(past.at(origin), *limits[origin], strict=True))
    ]
    errors = total(errors_at(origin) for origin in limits if origin + HORIZON <= days)
    return SeriesForecast(series, days, predictions, errors)


def by_level(forecasts: list[SeriesForecast]) -> dict[str, dict[str, Any]]:
    """Accuracy of each measure and level: {"tests": {"instrument": {...}}}."""
    groups: defaultdict[tuple[Measure, Level], list[Errors]] = defaultdict(list)
    for forecast in forecasts:
        if forecast.errors.forecasts:
            groups[forecast.series.measure, forecast.series.level].append(forecast.errors)
    metrics: dict[str, dict[str, Any]] = {measure.value: {} for measure in Measure}
    for measure in Measure:
        for level in Level:
            if errors := groups.get((measure, level)):
                accuracy = total(errors).metrics() or {}
                metrics[measure.value][level.value] = {"series": len(errors), **accuracy}
    return metrics


def fingerprint(history: History) -> str:
    digest = hashlib.sha256(f"{history.first_day} {history.last_day}".encode())
    for series in sorted(history.counts, key=repr):
        digest.update(repr(astuple(series)).encode())
        digest.update(np.asarray(history.counts[series], dtype="<f8").tobytes())
    return digest.hexdigest()


def run_forecast(engine: Engine, config: ForecastConfig) -> ForecastSummary:
    """Forecast the seven days after the last complete one. Without new data, nothing is stored."""
    began = time.perf_counter()
    summary = ForecastSummary(version_of(config))
    # One snapshot, so that an ingestion that runs at the same time cannot be half visible.
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        if not connection.scalar(select(func.pg_try_advisory_xact_lock(FORECAST_LOCK))):
            raise ForecastBusyError("another forecast is running")
        history = load_all(connection)
        if history is None:
            return summary
        forecasts = [forecast_series(history, series, config) for series in history.counts]
        summary.trained_from, summary.trained_to = history.first_day, history.last_day
        summary.series = len(forecasts)
        summary.too_short = sum(not forecast.days for forecast in forecasts)
        summary.empty_days = history.empty_days
        summary.metrics = by_level(forecasts)
        summary.stored = _store(connection, history, forecasts, config, summary)
        connection.commit()
    summary.seconds = time.perf_counter() - began
    logger.info(
        "workload forecast",
        extra={"fields": {
            "version": summary.version, "trained_to": str(summary.trained_to),
            "series": summary.series, "too_short": summary.too_short, "stored": summary.stored,
            "seconds": round(summary.seconds, 3),
        }},
    )  # fmt: skip
    return summary


def _store(
    connection: Connection,
    history: History,
    forecasts: list[SeriesForecast],
    config: ForecastConfig,
    summary: ForecastSummary,
) -> bool:
    now = {"last_run_at": func.now()}
    model = connection.execute(
        upsert(ModelVersion)
        .values(
            purpose=PURPOSE, name=NAME, version=summary.version,
            parameters=config.model_dump(mode="json"), **now,
        )
        .on_conflict_do_update(index_elements=["purpose", "name", "version"], set_=now)
        .returning(ModelVersion.id)
    ).scalar_one()  # fmt: skip

    sha256 = fingerprint(history)
    last = connection.execute(
        select(ForecastRun.model_version_id, ForecastRun.input_sha256)
        .order_by(ForecastRun.id.desc())
        .limit(1)
    ).one_or_none()
    if last is not None and (last.model_version_id, last.input_sha256) == (model, sha256):
        return False
    run = connection.execute(
        insert(ForecastRun).values(
            model_version_id=model, trained_from=history.first_day, trained_to=history.last_day,
            coverage=config.coverage, input_sha256=sha256, metrics=summary.metrics,
        ).returning(ForecastRun.id)
    ).scalar_one()  # fmt: skip
    rows = [
        {"run_id": run, **vars(f.series), "history_days": f.history_days,
         "metrics": f.errors.metrics()}
        for f in forecasts
    ]  # fmt: skip
    ids = connection.scalars(
        insert(ForecastSeries).returning(ForecastSeries.id, sort_by_parameter_order=True), rows
    )
    days = [
        {"series_id": key, **vars(day)}
        for key, forecast in zip(ids, forecasts, strict=True)
        for day in forecast.days
    ]
    if days:
        connection.execute(insert(WorkloadForecast), days)
    return True
