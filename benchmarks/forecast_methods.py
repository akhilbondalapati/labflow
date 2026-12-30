"""The forecasting methods that are compared, from trivial to complex.

Each gets the daily counts of all series up to the origin, one row per series, and returns seven
days for each. None of them sees anything later. The method that LabFlow uses is in
app/forecasting/model.py. SARIMA and Holt-Winters come from statsmodels, and gradient boosting from
scikit-learn, which are development dependencies only.
"""

import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX

from app.forecasting import model
from app.forecasting.config import HORIZON, WEEK, ForecastConfig
from app.forecasting.history import Floats

CONFIG = ForecastConfig()
MONTH = 4 * WEEK
REFIT = 4  # origins


def historical_mean(counts: Floats) -> Floats:
    return np.repeat(counts.mean(axis=1, keepdims=True), HORIZON, axis=1)


def naive(counts: Floats) -> Floats:
    return np.asarray(np.repeat(counts[:, -1:], HORIZON, axis=1))


def seasonal_naive(counts: Floats) -> Floats:
    return np.array([model.seasonal_naive(row) for row in counts])


def weekday_mean(weeks: int) -> Callable[[Floats], Floats]:
    """The average of the same weekday over the last weeks."""

    def predict(counts: Floats) -> Floats:
        recent = counts[:, -min(counts.shape[1] // WEEK, weeks) * WEEK :]
        return np.asarray(recent.reshape(len(counts), -1, WEEK).mean(axis=1))

    return predict


def weekday_smoothing(counts: Floats) -> Floats:
    return np.array([model.weekday_smoothing(row, CONFIG) for row in counts])


class Fitted:
    """A method that estimates its parameters separately for each series.

    That is slow, so the parameters are reused for a few origins. The data they are applied to is
    always complete up to the origin.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.parameters: dict[int, Any] = {}

    def __call__(self, counts: Floats) -> Floats:
        with warnings.catch_warnings():
            # They say that a parameter ended at its limit, which is normal without a trend.
            warnings.simplefilter("ignore")
            if self.calls % REFIT == 0:
                # Without any work, there is nothing to estimate, and the forecast is zero.
                self.parameters = {i: self.estimate(r) for i, r in enumerate(counts) if r.any()}
            self.calls += 1
            rows = [
                self.forecast(row, self.parameters[i])
                if i in self.parameters
                else np.zeros(HORIZON)
                for i, row in enumerate(counts)
            ]
        return np.asarray(np.maximum(rows, 0))

    def estimate(self, row: Floats) -> Any:
        raise NotImplementedError

    def forecast(self, row: Floats, parameters: Any) -> Floats:
        raise NotImplementedError


class HoltWinters(Fitted):
    """Exponential smoothing of the level, a damped trend and weekday factors."""

    def _model(self, row: Floats) -> Any:
        # One is added because factors cannot be fitted to zeros.
        return ExponentialSmoothing(
            row + 1, trend="add", damped_trend=True, seasonal="mul", seasonal_periods=WEEK,
            initialization_method="heuristic",
        )  # fmt: skip

    def estimate(self, row: Floats) -> Any:
        found = self._model(row).fit().params
        names = ("smoothing_level", "smoothing_trend", "smoothing_seasonal", "damping_trend")
        return {name: found[name] for name in names}

    def forecast(self, row: Floats, parameters: Any) -> Floats:
        fitted = self._model(row).fit(**parameters, optimized=False)
        return np.asarray(fitted.forecast(HORIZON) - 1)


class Sarima(Fitted):
    """SARIMA(1,0,1)(0,1,1) with a period of a week, on logarithms."""

    def _model(self, row: Floats) -> Any:
        return SARIMAX(
            np.log1p(row), order=(1, 0, 1), seasonal_order=(0, 1, 1, WEEK), concentrate_scale=True
        )

    def estimate(self, row: Floats) -> Any:
        return self._model(row).fit(disp=0, maxiter=50).params

    def forecast(self, row: Floats, parameters: Any) -> Floats:
        return np.asarray(np.expm1(self._model(row).filter(parameters).forecast(HORIZON)))


def _features(counts: Floats, origin: int) -> tuple[Floats, Floats]:
    """What is known at an origin, for each series and day ahead: lags and rolling means.

    Everything is relative to the mean of the last four weeks, so that a small laboratory can
    learn from a large one.
    """
    past = counts[:, :origin]
    scale = np.maximum(past[:, -MONTH:].mean(axis=1), 0.1)
    shared = [past[:, -1], past[:, -WEEK:].mean(axis=1), past[:, -2 * MONTH :].mean(axis=1)]
    rows = []
    for ahead in range(HORIZON):
        lags = [past[:, origin + ahead - WEEK * week] for week in range(1, 5)]
        relative = [column / scale for column in (*lags, np.mean(lags, axis=0), *shared)]
        day = np.full(len(counts), (origin + ahead) % WEEK)
        rows.append(np.column_stack([day, np.full(len(counts), ahead), *relative, scale]))
    return np.stack(rows, axis=1), scale


def gradient_boosting(counts: Floats) -> Floats:
    """One model for all series, trained at every origin on all earlier forecasts it could have
    made."""
    origin = counts.shape[1]
    known = range(MONTH, origin - HORIZON + 1)
    examples = [_features(counts, past) for past in known]
    features = np.concatenate([x.reshape(-1, x.shape[2]) for x, _ in examples])
    scales = np.concatenate([np.repeat(scale, HORIZON) for _, scale in examples])
    actual = np.concatenate([counts[:, past : past + HORIZON].ravel() for past in known])
    booster = HistGradientBoostingRegressor(
        max_iter=80, learning_rate=0.08, max_leaf_nodes=15, min_samples_leaf=100, random_state=0
    )
    booster.fit(features, actual / scales, sample_weight=scales)
    now, scale = _features(counts, origin)
    relative = booster.predict(now.reshape(-1, now.shape[2])).reshape(len(counts), HORIZON)
    return np.asarray(np.maximum(relative * scale[:, None], 0))


SHIPPED = model.NAME
BASELINE = "seasonal_naive"


def methods() -> dict[str, Callable[[Floats], Floats]]:
    """New for each dataset, because two of them remember parameters. Simple ones come first."""
    return {
        "historical_mean": historical_mean,
        "naive": naive,
        BASELINE: seasonal_naive,
        "weekday_mean_4_weeks": weekday_mean(4),
        "weekday_mean_8_weeks": weekday_mean(8),
        "weekday_mean_all_weeks": weekday_mean(1_000),
        SHIPPED: weekday_smoothing,
        "holt_winters": HoltWinters(),
        "sarima": Sarima(),
        "gradient_boosting": gradient_boosting,
    }
