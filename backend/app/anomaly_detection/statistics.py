"""Rolling baselines and scores. Every score is on one scale: standard deviations above normal.

All functions work on hourly arrays. Index h stands for the moment h, and `per_hour[h]` counts
what happened in the hour before it, so a value at index h never uses anything after h.
"""

import numpy as np
from scipy import special

from app.anomaly_detection.observations import Floats, Ints

DAY = 24
HIGHEST = 30.0  # Beyond this, "impossible by chance" says nothing more.


def per_hour(
    times: Floats, place: Ints, places: int, hours: int, weights: Floats | None = None
) -> Floats:
    """Events per place in each hour. An event at exactly h belongs to the hour before h."""
    known = ~np.isnan(times) & (place >= 0) & (times <= hours)
    hour = np.ceil(times[known]).astype(np.int64)
    flat = np.bincount(
        place[known] * (hours + 1) + hour,
        weights=None if weights is None else weights[known],
        minlength=places * (hours + 1),
    )
    return flat.reshape(places, hours + 1).astype(float)


def trailing(hourly: Floats, window: int, skip: int = 0) -> Floats:
    """Sum of the last `window` hours, leaving out the most recent `skip`."""
    total = np.cumsum(hourly, axis=1)
    hours = np.arange(hourly.shape[1])
    padded = np.concatenate([np.zeros((len(hourly), 1)), total], axis=1)
    end = np.maximum(hours - skip + 1, 0)
    return np.asarray(padded[:, end] - padded[:, np.maximum(end - window, 0)])


def z_of_tail(probability: Floats) -> Floats:
    """The z-score whose upper tail has this probability."""
    lowest = special.ndtr(-HIGHEST)
    return np.asarray(-special.ndtri(np.clip(probability, lowest, 1 - 1e-16)))


def z_of_count(count: Floats, trials: Floats, rate: Floats) -> Floats:
    """How surprising it is to see this many or more, if each trial has the given rate."""
    tail = np.where(count > 0, special.betainc(np.maximum(count, 1), trials - count + 1, rate), 1.0)
    return z_of_tail(tail)
