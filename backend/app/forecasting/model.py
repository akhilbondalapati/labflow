"""The forecast itself: one series of daily counts in, seven numbers out."""

import numpy as np

from app.forecasting.config import HORIZON, WEEK, ForecastConfig
from app.forecasting.history import Floats

NAME = "weekday_smoothing"
# Raise this whenever the same data and settings would give another forecast.
VERSION = "1"


def weekday_smoothing(counts: Floats, config: ForecastConfig) -> Floats:
    """The current level times the usual pattern of a week.

    The pattern changes slowly and is hard to see in few weeks, so it is the plain average of
    many. The level changes faster, so recent days count more: a day loses half its weight in
    each half-life. Comparing the level with the pattern, instead of a plain average, keeps a
    quiet Sunday from looking like falling demand.
    """
    weeks = min(len(counts) // WEEK, config.pattern_weeks)
    recent = counts[-weeks * WEEK :]
    if not recent.any():
        return np.zeros(HORIZON)
    pattern = recent.reshape(weeks, WEEK).mean(axis=0)
    age = np.arange(len(recent))[::-1]
    weight = 0.5 ** (age / config.half_life_days)
    level = (recent * weight).sum() / (np.tile(pattern, weeks) * weight).sum()
    return np.asarray(level * pattern)


def seasonal_naive(counts: Floats) -> Floats:
    """The same weekday one week earlier: what every other method has to beat."""
    return counts[-WEEK:]
