"""Turns hourly findings into alerts: one for each anomaly, with an explanation in words."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.detectors import Signal, detect
from app.anomaly_detection.observations import Bools, Floats, Ints, Observations, Place
from app.anomaly_detection.statistics import DAY
from app.models.analysis import Category, Severity

SEVERITIES = list(Severity)
HOURS_BEFORE = 7 * DAY  # shown before an alert


@dataclass(frozen=True)
class Alert:
    """What was known when the alert was raised, except `resolved_at`, `severity` and
    `evidence["peak"]`, which follow the anomaly until it is over, and `series`, which goes on for
    another day."""

    category: Category
    place: Place
    window_start: datetime
    window_end: datetime
    detected_at: datetime
    resolved_at: datetime | None
    severity: Severity
    score: float
    observed: float
    expected: float
    evidence: dict[str, Any]
    series: dict[str, Any]


def find_alerts(data: Observations, config: DetectionConfig) -> list[Alert]:
    alerts = [
        _describe(signal, place, found, end, data)
        for signal in detect(data, config)
        for place, found, end in episodes(signal, ready_from(data, config))
    ]
    return sorted(alerts, key=lambda a: (a.detected_at, a.category, a.place.name))


def ready_from(data: Observations, config: DetectionConfig) -> dict[Place, float]:
    """A place is compared with its own past, so a new instrument needs some first."""
    return {
        place: data.first_seen(place) + config.warmup_days * DAY
        for place in (*data.departments, *data.instruments)
    }


def episodes(signal: Signal, ready: dict[Place, float]) -> Iterator[tuple[int, Ints, int | None]]:
    """Each stretch of trouble: the place, the hours at which it was evident, and its end."""
    for index, place in enumerate(signal.places):
        for found, end in _spans(signal, index, ready[place]):
            yield index, found, end


def _spans(signal: Signal, place: int, ready: float) -> list[tuple[Ints, int | None]]:
    """The hours at which each anomaly was evident, and the hour from which it was over.

    It takes a high score to raise an alert, and only half of it to keep one, so a score that
    moves around the threshold does not raise the same alert again and again.
    """
    score, rule = signal.score[place], signal.rule
    raised = (score >= rule.threshold) & (signal.effect[place] >= rule.least_effect)
    raised &= np.arange(len(score)) >= ready
    lasting = np.flatnonzero(raised | (score >= rule.threshold / 2))
    spans: list[tuple[Ints, int | None]] = []
    # Quiet for this long means that it is over.
    breaks = np.flatnonzero(np.diff(lasting) > rule.quiet_hours) + 1
    for part in np.split(lasting, breaks):
        found = part[raised[part]]
        if len(found):
            over = int(part[-1]) + 1
            still_open = over + rule.quiet_hours > len(score)
            spans.append((found, None if still_open else over))
    return spans


def _describe(
    signal: Signal, place: int, evident: Ints, end: int | None, data: Observations
) -> Alert:
    begin = int(evident[0])
    peak = int(evident[signal.effect[place, evident].argmax()])
    levels = {signal.level(place, hour) for hour in evident.tolist()}
    window = float(signal.window[place, begin])
    detected_at = data.at(begin)
    lag = float(signal.lag)
    window_end = data.at(begin - lag)
    where = signal.places[place]
    evidence: dict[str, Any] = {"window_hours": round(window, 2)}
    evidence |= {k: round(float(v[place, begin]), 4) for k, v in signal.details.items()}
    if signal.category is Category.MEASUREMENT_SHIFT:
        evidence |= _result_shift(data, signal, place, begin, window)
    numbers = _numbers(signal, place, begin)
    evidence["summary"] = _explain(signal.category, where, window, numbers, evidence)
    evidence["peak"] = {"at": data.at(peak).isoformat(), **_numbers(signal, place, peak)}
    return Alert(
        category=signal.category,
        place=where,
        window_start=window_end - timedelta(hours=window),
        window_end=window_end,
        detected_at=detected_at,
        resolved_at=None if end is None else data.at(end),
        severity=max(levels, key=SEVERITIES.index),
        score=numbers["score"],
        observed=numbers["observed"],
        expected=numbers["expected"],
        evidence=evidence,
        series=_series(signal, place, begin, end, window, data),
    )


def _series(
    signal: Signal, place: int, begin: int, end: int | None, window: float, data: Observations
) -> dict[str, Any]:
    """The same numbers for every hour around the alert, to show what was usual before it.

    They are for windows of one length, that of the alert, because the number of samples in three
    hours cannot be compared with that in ten.
    """
    hours = slice(max(0, begin - HOURS_BEFORE), min(data.hours, (end or data.hours) + DAY) + 1)
    values = signal.by_window.get(window) or {
        "observed": signal.observed, "expected": signal.expected
    }  # fmt: skip
    # Without a single test there is no duration and no share, which is not the same as zero.
    basis = values.get("of", values.get("runs"))
    known = np.full(data.hours + 1, True) if basis is None else basis[place] > 0

    def listed(numbers: Floats, valid: Bools) -> list[float | None]:
        return [
            round(float(number), 4) if ok else None
            for number, ok in zip(numbers[place, hours], valid[hours], strict=True)
        ]

    score = signal.score
    return {
        "start": data.at(hours.start).isoformat(),
        "observed": listed(values["observed"], known),
        "expected": listed(values["expected"], known),
        "score": listed(score, np.isfinite(score[place])),
    }


def _numbers(signal: Signal, place: int, hour: int) -> dict[str, float]:
    return {
        name: round(float(getattr(signal, name)[place, hour]), 4)
        for name in ("score", "observed", "expected")
    }


def _result_shift(
    data: Observations, signal: Signal, place: int, hour: int, window: float
) -> dict[str, float]:
    """In which direction the results themselves moved, compared with the weeks before.

    Quality control says that something is off, but not which way. Each test is compared with
    itself. Tests whose results vary little say more, so they weigh more.
    """
    whole = signal.places[place].instrument_id is None
    here = (data.department if whole else data.instrument) == place
    usable = here & (data.value > 0) & (data.ended <= hour)
    recent = data.ended > hour - window
    before = ~recent & (data.ended > hour - window - 28 * DAY)
    total = weight = 0.0
    for test in np.unique(data.test[usable]).tolist():
        now = np.log(data.value[usable & recent & (data.test == test)])
        then = np.log(data.value[usable & before & (data.test == test)])
        if len(now) < 3 or len(then) < 20:
            continue
        variance = float(then.var(ddof=1)) * (1 / len(now) + 1 / len(then))
        if variance > 0:
            total += (float(now.mean()) - float(then.mean())) / variance
            weight += 1 / variance
    if not weight:
        return {}
    return {"result_shift": round(total / weight, 4), "result_shift_error": round(weight**-0.5, 4)}


def _explain(
    category: Category, place: Place, window: float, n: dict[str, float], evidence: dict[str, Any]
) -> str:
    """One or two sentences that a laboratory manager can check against the numbers."""
    observed, expected = n["observed"], n["expected"]
    ratio = observed / expected if expected else 0.0
    hours = f"{window:.0f} hours"
    name = place.name
    match category:
        case Category.WORKLOAD:
            return (
                f"{observed:.0f} samples arrived at {name} in {hours}. About {expected:.0f} are"
                " usual at this time of the week."
            )
        case Category.QUEUE_LENGTH:
            most = round(evidence["usual_high"])
            usual = f"{most} or fewer" if most else "none"
            return (
                f"On average {observed:.0f} tests were waiting at {name} during the last {hours}."
                f" At this time of day, there are usually {usual}."
            )
        case Category.TURNAROUND_TIME:
            return (
                f"Tests on {name} suddenly take {observed:.0f} minutes instead of"
                f" {expected:.0f}, measured on {evidence['runs']:.0f} tests in {hours}."
            )
        case Category.PERFORMANCE_DEGRADATION:
            return (
                f"{name} was at least {ratio - 1:.0%} slower than usual on each of the last two"
                " days. This is a lasting change, not a short interruption."
            )
        case Category.FAILURE_RATE:
            return (
                f"{evidence['count']:.0f} of {evidence['of']:.0f} tests on {name} failed in"
                f" {hours} ({observed:.0%}). The usual rate is {expected:.1%}."
            )
        case Category.REJECTION_RATE:
            return (
                f"{evidence['count']:.0f} of {evidence['of']:.0f} rows from {name} were rejected"
                f" in {hours} ({observed:.0%}). The usual rate is {expected:.1%}."
            )
        case Category.MEASUREMENT_SHIFT:
            text = (
                f"Quality control flagged {evidence['count']:.0f} of {evidence['of']:.0f} results"
                f" on {name} in {hours} ({observed:.0%} instead of {expected:.1%})."
            )
            shift, error = evidence.get("result_shift", 0), evidence.get("result_shift_error", 1)
            if abs(shift) > 2 * error:
                direction = "higher" if shift > 0 else "lower"
                text += f" Results are about {abs(shift):.0%} {direction} than before."
            if place.instrument is None:
                text += (
                    " Every instrument is affected, so the cause is probably shared, such as a"
                    " new reagent batch."
                )
            return text
        case Category.INSTRUMENT_OUTAGE:
            return (
                f"{name} has not started a test for {window:.1f} hours, while"
                f" {observed:.0f} tests started on the department's other instruments."
            )
