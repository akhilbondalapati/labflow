from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.forecasting.history import Level
from app.models.analysis import Measure


class ForecastRunInfo(BaseModel):
    """Which method made the forecasts, when, and from which data."""

    model: str = Field(examples=["weekday_smoothing"])
    version: str = Field(description="other settings count as another version")
    generated_at: datetime
    trained_from: date
    trained_to: date = Field(description="last day the forecast knew. It starts one day later")
    coverage: float = Field(description="intended share of actual values inside the interval")
    required_history_days: int = Field(description="places with less history have no forecast")


class Accuracy(BaseModel):
    """Errors of forecasts for past days, each made only from the days before it."""

    forecasts: int = Field(description="days forecast, one to seven days ahead")
    zero_days: int = Field(description="days without any workload, which MAPE leaves out")
    mae: float = Field(description="mean absolute error, per day")
    rmse: float = Field(description="root mean squared error, per day")
    mape: float | None = Field(description="mean of |error| / actual, over days above zero")
    wape: float | None = Field(description="sum of |error| / sum of actual, over all days")
    interval_coverage: float = Field(description="share of days that were inside the interval")
    seasonal_naive_mae: float = Field(
        description="mean absolute error of repeating the same weekday of the week before"
    )


class ForecastDay(BaseModel):
    date: date
    predicted: float
    lower: float
    upper: float
    actual: int | None = Field(description="null as long as the day is not over")


class ForecastStatus(StrEnum):
    READY = "ready"
    INSUFFICIENT_HISTORY = "insufficient_history"


class ForecastSeriesItem(BaseModel):
    group: str | None = Field(description="null without group_by")
    status: ForecastStatus
    history_days: int
    accuracy: Accuracy | None = Field(description="null if there are too few past days")
    past: list[ForecastDay] = Field(
        description="up to four weeks before the forecast, each forecast from the weeks before it"
    )
    forecast: list[ForecastDay] = Field(description="the seven days after trained_to")


class Forecasts(BaseModel):
    measure: Measure
    run: ForecastRunInfo | None = Field(description="null if no forecast was made yet")
    series: list[ForecastSeriesItem]


class LevelAccuracy(Accuracy):
    measure: Measure
    level: Level
    series: int = Field(description="number of places or categories that were measured")


class ForecastEvaluation(BaseModel):
    run: ForecastRunInfo | None = Field(description="null if no forecast was made yet")
    levels: list[LevelAccuracy]
