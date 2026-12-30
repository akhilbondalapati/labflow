"""What the forecast would have said on every past day, and what follows from its errors.

An origin is a number of known days. The forecast made there uses only those days, and covers the
seven after them. This gives two things: honest measures of accuracy, and prediction intervals.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.forecasting.config import HORIZON, WARMUP, ForecastConfig
from app.forecasting.history import Floats

AHEAD = np.arange(HORIZON)


@dataclass(frozen=True)
class WalkForward:
    """The forecast of every origin from WARMUP on. The last row is the real one."""

    counts: Floats
    predicted: Floats  # one row per origin, one column per day ahead

    def at(self, origin: int) -> Floats:
        return np.asarray(self.predicted[origin - WARMUP])

    def interval(self, origin: int, config: ForecastConfig) -> tuple[Floats, Floats]:
        """Limits that should contain the given share of actual counts.

        This is split conformal prediction. Errors are divided by the square root of the
        forecast, because the noise of a count grows that way, and so a quiet Sunday and a busy
        Monday can be compared. The width is the error that the given share of past forecasts
        stayed below. No distribution is assumed, only that errors keep their size. Only errors
        that were known at the origin are used.
        """
        origins = np.arange(WARMUP, origin)[:, None]
        target = origins + AHEAD
        known = (target < origin) & (target >= origin - config.calibration_days)
        forecast = self.predicted[: origin - WARMUP][known]
        errors = np.sort(np.abs(self.counts[target[known]] - forecast) / _scale(forecast))
        # The +1 stands for the new day, which is one more error of the same kind.
        rank = min(math.ceil((len(errors) + 1) * config.coverage), len(errors))
        expected = self.at(origin)
        margin = errors[rank - 1] * _scale(expected)
        # Counts are whole numbers, and never negative.
        return np.floor(np.maximum(expected - margin, 0)), np.ceil(expected + margin)


def _scale(forecast: Floats) -> Floats:
    return np.asarray(np.sqrt(np.maximum(forecast, 1)))


def walk_forward(counts: Floats, predict: Callable[[Floats], Floats]) -> WalkForward:
    origins = range(WARMUP, len(counts) + 1)
    return WalkForward(counts, np.array([predict(counts[:origin]) for origin in origins]))


@dataclass(frozen=True)
class Errors:
    """Sums over many forecasts, so that series can be added up to a level."""

    forecasts: int = 0
    volume: float = 0
    absolute: float = 0
    squared: float = 0
    relative: float = 0  # over days that are not zero, where alone it is defined
    zero_days: int = 0
    covered: int = 0
    baseline: float = 0  # absolute error of the seasonal naive forecast

    def __add__(self, other: "Errors") -> "Errors":
        return Errors(*(a + b for a, b in zip(self._values(), other._values(), strict=True)))

    def _values(self) -> tuple[Any, ...]:
        return tuple(vars(self).values())

    def metrics(self) -> dict[str, float | int | None] | None:
        """None if nothing was measured. A percentage is None if everything was zero."""
        if not self.forecasts:
            return None
        n, busy = self.forecasts, self.forecasts - self.zero_days
        values = {
            "mae": self.absolute / n,
            "rmse": math.sqrt(self.squared / n),
            "mape": self.relative / busy if busy else None,
            "wape": self.absolute / self.volume if self.volume else None,
            "interval_coverage": self.covered / n,
            "seasonal_naive_mae": self.baseline / n,
        }
        rounded = {k: None if v is None else round(v, 4) for k, v in values.items()}
        return {"forecasts": n, "zero_days": self.zero_days, **rounded}


def compare(
    actual: Floats, predicted: Floats, limits: tuple[Floats, Floats], naive: Floats
) -> Errors:
    error, busy = np.abs(predicted - actual), actual > 0
    return Errors(
        forecasts=len(actual),
        volume=float(actual.sum()),
        absolute=float(error.sum()),
        squared=float((error**2).sum()),
        relative=float((error[busy] / actual[busy]).sum()),
        zero_days=int((~busy).sum()),
        covered=int(((actual >= limits[0]) & (actual <= limits[1])).sum()),
        baseline=float(np.abs(naive - actual).sum()),
    )


def total(errors: Iterable[Errors]) -> Errors:
    return sum(errors, Errors())
