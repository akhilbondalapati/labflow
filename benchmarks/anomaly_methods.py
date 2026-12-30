"""Other ways to score the same evidence, to compare with LabFlow's own detectors.

The comparison is about scores alone. Every method gets the same data, the same condition on the
size of the effect, and the same rules for opening and closing an alert, which are the ones that
LabFlow uses. All scores are roughly on one scale: standard deviations above normal.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from sklearn.ensemble import IsolationForest

from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.detectors import (
    NOT_HERE,
    Signal,
    _flat,
    _pad,
    detect,
)
from app.anomaly_detection.observations import Floats, Observations
from app.anomaly_detection.statistics import DAY, HIGHEST, per_hour, trailing
from app.models.analysis import Category

Centre = Callable[[Floats], tuple[Floats, Floats]]


@dataclass(frozen=True)
class Evidence:
    """What a method may use. There is no answer key in it."""

    data: Observations
    signals: list[Signal]  # LabFlow's own detectors
    measures: list[Floats]  # one plain hourly number for each of them
    fit: slice  # the hours that a method may learn from


def gather(data: Observations, config: DetectionConfig, fit_days: int) -> Evidence:
    signals = detect(data, config)
    return Evidence(
        data,
        signals,
        [_measure(signal, data) for signal in signals],
        slice(config.warmup_days * DAY, fit_days * DAY + 1),
    )


def _measure(signal: Signal, data: Observations) -> Floats:
    """What someone would plot for each kind of anomaly, over one fixed window.

    Run times are already divided by what is usual for the test, because otherwise the mix of
    tests would hide everything else.
    """
    whole = signal.places == data.departments
    place = data.department if whole else data.instrument
    places, hours = len(signal.places), data.hours

    def share(event: Floats, of: Floats, window: int, lag: int = 0) -> Floats:
        return trailing(event, window, lag) / np.maximum(trailing(of, window, lag), 1)

    match signal.category:
        case Category.WORKLOAD:
            _, first = np.unique(data.sample, return_index=True)
            return trailing(per_hour(data.arrived[first], place[first], places, hours), 6)
        case Category.QUEUE_LENGTH:
            return signal.observed
        case Category.TURNAROUND_TIME | Category.PERFORMANCE_DEGRADATION:
            return np.log(np.maximum(signal.observed, 1e-9) / np.maximum(signal.expected, 1e-9))
        case Category.FAILURE_RATE:
            failed = per_hour(data.ended[data.failed], place[data.failed], places, hours)
            return share(failed, per_hour(data.ended, place, places, hours), 12)
        case Category.REJECTION_RATE:
            rejected = per_hour(data.rejected, data.rejected_department, places, hours)
            arrived = per_hour(data.arrived, place, places, hours)
            return share(rejected, arrived + rejected, 12, signal.lag)
        case Category.MEASUREMENT_SHIFT:
            flagged = per_hour(data.ended[data.flagged], place[data.flagged], places, hours)
            return share(flagged, per_hour(data.ended, place, places, hours), 72)
        case Category.INSTRUMENT_OUTAGE:
            return signal.effect


# Classical control limits: how far is the number from the same hour of earlier days?


def _mean(past: Floats) -> tuple[Floats, Floats]:
    return past.mean(axis=1), past.std(axis=1)


def _median(past: Floats) -> tuple[Floats, Floats]:
    middle = np.median(past, axis=1)
    return middle, 1.4826 * np.median(np.abs(past - middle[:, None]), axis=1)


def _quartiles(past: Floats) -> tuple[Floats, Floats]:
    low, high = np.percentile(past, [25, 75], axis=1)
    return high, (high - low) / 1.349


def _weighted(past: Floats) -> tuple[Floats, Floats]:
    """An exponentially weighted moving average: each day counts 20% less than the next."""
    weights = 0.8 ** np.arange(past.shape[1])[::-1]
    middle = np.average(past, axis=1, weights=weights)
    return middle, np.sqrt(np.average((past - middle[:, None]) ** 2, axis=1, weights=weights))


def deviation(measure: Floats, evidence: Evidence, limits: Centre) -> Floats:
    """Distance from the same hour on earlier days of the same type, in standard deviations."""
    data = evidence.data
    counts = _pad(measure)
    weekend = np.array([data.at(DAY * d).weekday() >= 5 for d in range(counts.shape[1])])
    # Many of these numbers are zero most of the time, and so would be their spread.
    smallest = max(0.25 * float(measure[:, evidence.fit].std()), 1e-9)
    score = np.zeros_like(counts)
    for day in range(1, counts.shape[1]):
        past = np.arange(max(0, day - 28), day)
        past = past[weekend[past] == weekend[day]]
        if len(past) >= 2:
            middle, spread = limits(counts[:, past])
            score[:, day] = (counts[:, day] - middle) / np.maximum(spread, smallest)
    return np.asarray(_flat(score, data.hours))


def _with(signal: Signal, score: Floats) -> Signal:
    # Whether a finding belongs to one instrument or to all is decided once, for every method.
    return replace(signal, score=np.where(np.isneginf(signal.score), NOT_HERE, score))


def _limits(limits: Centre) -> Callable[[Evidence], list[Signal]]:
    def method(evidence: Evidence) -> list[Signal]:
        return [
            _with(signal, deviation(measure, evidence, limits))
            for signal, measure in zip(evidence.signals, evidence.measures, strict=True)
        ]

    return method


# Isolation Forest


def isolation(features: Floats, fit: slice, sample: int = 256) -> Floats:
    """How easily each hour can be told apart from the others, learned without labels.

    The forest's own scale has no meaning, so the score is its distance from the usual score.
    """
    kinds = features.shape[2]
    past = features[:, fit].reshape(-1, kinds)
    forest = IsolationForest(
        n_estimators=200, max_samples=min(sample, len(past)), random_state=0
    ).fit(past)
    score = -forest.score_samples(features.reshape(-1, kinds)).reshape(features.shape[:2])
    usual = score[:, fit]
    # Not the median deviation: it is zero if most hours look the same.
    return np.asarray((score - np.median(usual)) / max(float(usual.std()), 1e-9))


def _change(values: Floats, hours: int = 6) -> Floats:
    """The difference from a few hours ago."""
    before = np.concatenate([np.repeat(values[:, :1], hours, axis=1), values[:, :-hours]], axis=1)
    return np.asarray(values - before)


def _clock(evidence: Evidence, places: int) -> list[Floats]:
    data = evidence.data
    hours = np.arange(data.hours + 1)
    angle = 2 * np.pi * hours / DAY
    weekend = np.array([data.at(max(int(h) - 1, 0)).weekday() >= 5 for h in hours], dtype=float)
    return [np.tile(values, (places, 1)) for values in (np.sin(angle), np.cos(angle), weekend)]


def one_forest(evidence: Evidence) -> list[Signal]:
    """The usual way to apply it: all numbers of a place go into one forest.

    There is one forest for departments and one for instruments. A forest does not say what is
    wrong, so an alert gets the category whose number is furthest from normal.
    """
    data = evidence.data
    result: list[Signal | None] = [None] * len(evidence.signals)
    for places in (data.departments, data.instruments):
        here = [i for i, signal in enumerate(evidence.signals) if signal.places == places]
        distances = [deviation(evidence.measures[i], evidence, _mean) for i in here]
        numbers = [evidence.measures[i] for i in here]
        features = [*numbers, *distances, *map(_change, numbers), *_clock(evidence, len(places))]
        score = isolation(np.stack(features, axis=2), evidence.fit)
        furthest = np.stack(distances).argmax(axis=0)
        for position, i in enumerate(here):
            own = np.where(furthest == position, score, 0)
            result[i] = _with(evidence.signals[i], own)
    return [signal for signal in result if signal is not None]


def forest_per_category(evidence: Evidence) -> list[Signal]:
    """One forest for each category, on everything that is known about it."""
    found = []
    for signal, measure in zip(evidence.signals, evidence.measures, strict=True):
        own = _own_score(signal)
        features = [
            own, np.log(np.maximum(signal.effect, 1e-3)), _change(own), measure,
            deviation(measure, evidence, _mean), deviation(measure, evidence, _weighted),
        ]  # fmt: skip
        found.append(_with(signal, isolation(np.stack(features, axis=2), evidence.fit, 4096)))
    return found


def forest_on_detectors(evidence: Evidence) -> list[Signal]:
    """The best of the versions that were tried on the development data.

    It sees only the score and the effect of LabFlow's own detector. Values below normal are set
    to normal, because a forest would otherwise find a very quiet hour just as strange.
    """
    found = []
    for signal in evidence.signals:
        numbers = [_own_score(signal), np.log(np.maximum(signal.effect, 1e-3))]
        features = np.maximum(np.stack(numbers, axis=2), 0)
        found.append(_with(signal, isolation(features, evidence.fit, 4096)))
    return found


def _own_score(signal: Signal) -> Floats:
    return np.clip(signal.score, -HIGHEST, HIGHEST)


def own_detectors(evidence: Evidence) -> list[Signal]:
    return evidence.signals


METHODS: dict[str, Callable[[Evidence], list[Signal]]] = {
    "statistical": own_detectors,
    "z_score": _limits(_mean),
    "mad": _limits(_median),
    "iqr": _limits(_quartiles),
    "ewma": _limits(_weighted),
    "isolation_forest": one_forest,
    "isolation_forest_per_category": forest_per_category,
    "isolation_forest_on_detectors": forest_on_detectors,
}
