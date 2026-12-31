"""One function for each kind of anomaly. All of them look at every full hour of the data.

Each compares a place with its own recent past, so a slow instrument is not anomalous for being
slower than another. Nothing here looks ahead: a value for hour h uses only what was known at h.
"""

from dataclasses import dataclass, field

import numpy as np
from scipy import special

from app.anomaly_detection.config import DetectionConfig, Rule
from app.anomaly_detection.observations import Floats, Ints, Observations, Place
from app.anomaly_detection.statistics import (
    DAY,
    HIGHEST,
    per_hour,
    trailing,
    z_of_count,
    z_of_tail,
)
from app.models.analysis import Category, Severity

NOT_HERE = -np.inf  # The score where another signal covers the same finding.
CORE = ("score", "observed", "expected", "effect", "window")


@dataclass
class Signal:
    """What one detector saw: a row for each place and a column for each hour."""

    category: Category
    places: tuple[Place, ...]
    rule: Rule
    score: Floats
    observed: Floats
    expected: Floats
    effect: Floats
    window: Floats  # hours of data behind the score
    details: dict[str, Floats] = field(default_factory=dict)
    lag: int = 0  # hours between the end of that window and now
    # With several window lengths, the observed and expected values of each of them.
    by_window: dict[float, dict[str, Floats]] = field(default_factory=dict)

    def level(self, place: int, hour: int) -> Severity:
        effect = self.effect[place, hour]
        if effect >= self.rule.high:
            return Severity.HIGH
        return Severity.MEDIUM if effect >= self.rule.medium else Severity.LOW


def _signal(
    category: Category, places: tuple[Place, ...], rule: Rule, options: list[dict[str, Floats]]
) -> Signal:
    """Of several window lengths, the one with the highest score counts at each hour."""
    values = _best(options)
    core = {name: values[name] for name in CORE}
    details = {name: value for name, value in values.items() if name not in CORE}
    by_window = {float(option["window"]): option for option in options}
    return Signal(
        category, places, rule, details=details, by_window=by_window, **core  # type: ignore[arg-type]
    )  # fmt: skip


def _best(options: list[dict[str, Floats]]) -> dict[str, Floats]:
    best = np.stack([o["score"] for o in options]).argmax(axis=0)
    return {
        name: np.choose(best, [np.broadcast_to(o[name], best.shape) for o in options])
        for name in options[0]
    }


def _pad(hourly: Floats) -> Floats:
    """From places x hours to places x days x 24."""
    values = hourly[:, 1:]
    days = -(-values.shape[1] // DAY)
    padded = np.zeros((len(values), days * DAY))
    padded[:, : values.shape[1]] = values
    return padded.reshape(len(values), days, DAY)


def _flat(daily: Floats, hours: int) -> Floats:
    flat = daily.reshape(len(daily), -1)[:, :hours]
    return np.concatenate([np.zeros((len(flat), 1)), flat], axis=1)


# Workload: a rolling mean by weekday and hour


def workload(data: Observations, config: DetectionConfig) -> Signal:
    _, first = np.unique(data.sample, return_index=True)
    arrivals = per_hour(
        data.arrived[first], data.department[first], len(data.departments), data.hours
    )
    counts = _pad(arrivals)
    days = counts.shape[1]
    totals = counts.sum(axis=2)
    typical = totals.copy()
    expected = np.zeros_like(counts)
    known = np.zeros_like(counts)
    for day in range(7, days):
        past = slice(max(0, day - config.baseline_days), day)
        same = np.arange(day - 7, max(0, day - config.baseline_days) - 1, -7)
        profile = counts[:, past].sum(axis=1)
        share = (profile + 0.1) / (profile + 0.1).sum(axis=1, keepdims=True)
        level = typical[:, same].mean(axis=1, keepdims=True)
        expected[:, day] = level * share
        known[:, day] = typical[:, same].sum(axis=1, keepdims=True)
        # An unusually busy day counts as an ordinary one in later baselines.
        busy = totals[:, day] > 1.4 * level[:, 0] + 3 * np.sqrt(level[:, 0])
        typical[busy, day] = level[busy, 0]
    hourly, basis = _flat(expected, data.hours), _flat(known, data.hours)

    def look(window: int) -> dict[str, Floats]:
        seen, usual = trailing(arrivals, window), np.maximum(trailing(hourly, window), 0.1)
        # Demand varies from day to day, and the usual level is itself an estimate.
        variance = config.daily_variation**2 + 1 / np.maximum(basis, 1)
        shape = 1 / variance
        tail = np.where(
            seen > 0,
            special.betainc(np.maximum(seen, 1), shape, usual / (usual + shape)),
            1.0,
        )
        return {
            "score": z_of_tail(tail), "observed": seen, "expected": usual,
            "effect": seen / usual, "window": np.array(float(window)),
        }  # fmt: skip

    return _signal(
        Category.WORKLOAD, data.departments, config.workload,
        [look(window) for window in (3, 6, 10)],
    )  # fmt: skip


# Queue: the interquartile range of the same time of day

QUEUE_HOURS = 3


def queue_length(data: Observations, config: DetectionConfig) -> Signal:
    places = len(data.departments)
    came = per_hour(data.arrived, data.department, places, data.hours)
    left = per_hour(data.started, data.department, places, data.hours)
    # Average over a few hours: the area under the queue, without going through every minute.
    hours = np.arange(data.hours + 1)
    moments = per_hour(data.arrived, data.department, places, data.hours, data.arrived)
    moments -= per_hour(data.started, data.department, places, data.hours, data.started)
    area = hours * np.cumsum(came - left, axis=1) - np.cumsum(moments, axis=1)
    waiting = trailing(np.diff(area, axis=1, prepend=0), QUEUE_HOURS) / QUEUE_HOURS
    counts = _pad(waiting)
    near = np.stack([np.roll(waiting, shift, axis=1) for shift in (1, 0, -1)])
    around = np.stack([_pad(n) for n in near], axis=3)  # the hour before and after as well
    days = counts.shape[1]
    weekend = np.array([data.at(24 * d).weekday() >= 5 for d in range(days)])
    quartiles = np.zeros((3, *counts.shape))
    for day in range(1, days):
        past = np.arange(max(0, day - config.baseline_days), day)
        past = past[weekend[past] == weekend[day]]
        if len(past):
            block = around[:, past].transpose(0, 2, 1, 3).reshape(places, DAY, -1)
            quartiles[:, :, day] = np.percentile(block, [25, 50, 75], axis=2)
    low, middle, high = (_flat(q, data.hours) for q in quartiles)
    spread = np.maximum((high - low) / 1.349, 0.5)
    return Signal(
        Category.QUEUE_LENGTH, data.departments, config.queue_length,
        score=np.minimum((waiting - middle) / spread, HIGHEST),
        observed=waiting, expected=middle, effect=waiting / np.maximum(high, 1),
        window=np.full_like(waiting, QUEUE_HOURS), details={"usual_high": high},
    )  # fmt: skip


# Run times: the median absolute deviation for each instrument and test


@dataclass
class RunTimes:
    """How much longer than usual each finished run took, as a logarithm."""

    instrument: Ints
    ended: Floats
    excess: Floats
    spread: Floats
    minutes: Floats
    usual: Floats


def run_times(data: Observations, config: DetectionConfig) -> RunTimes:
    done = np.flatnonzero(~np.isnan(data.ended) & (data.instrument >= 0))
    done = done[np.lexsort((data.ended[done], data.test[done], data.instrument[done]))]
    ended = data.ended[done]
    minutes = (ended - data.started[done]) * 60
    log = np.log(minutes)
    group = data.instrument[done] * len(data.tests) + data.test[done]
    usual, spread = np.full(len(done), np.nan), np.full(len(done), np.nan)
    edges = np.flatnonzero(np.diff(group, prepend=-1, append=-1))
    for begin, end in zip(edges[:-1].tolist(), edges[1:].tolist(), strict=True):
        times, values = ended[begin:end], log[begin:end]
        days = np.arange(np.ceil(times[-1] / DAY) + 1) * DAY
        # A run is compared with those that ended before midnight, never with itself.
        first = np.searchsorted(times, days - config.baseline_days * DAY)
        last = np.searchsorted(times, days, side="right")
        for a, b, c in zip(first[:-1].tolist(), last[:-1].tolist(), last[1:].tolist(), strict=True):
            if c > b and b - a >= 10:
                middle = np.median(values[a:b])
                usual[begin + b : begin + c] = middle
                spread[begin + b : begin + c] = 1.4826 * np.median(np.abs(values[a:b] - middle))
    known = ~np.isnan(usual)
    return RunTimes(
        data.instrument[done][known], ended[known], (log - usual)[known],
        np.maximum(spread[known], 0.02), minutes[known], np.exp(usual[known]),
    )  # fmt: skip


def _sums(runs: RunTimes, values: Floats, places: int, hours: int) -> Floats:
    hour = np.ceil(runs.ended).astype(np.int64)
    flat = np.bincount(
        runs.instrument * (hours + 1) + hour, weights=values, minlength=places * (hours + 1)
    )
    return flat.reshape(places, hours + 1)


def turnaround_time(data: Observations, runs: RunTimes, config: DetectionConfig) -> Signal:
    """A sudden slowdown of one instrument."""
    places = len(data.instruments)
    ones, excess, variance, minutes, usual = (
        _sums(runs, v, places, data.hours)
        for v in (
            np.ones_like(runs.excess), runs.excess, runs.spread**2, runs.minutes, runs.usual
        )
    )  # fmt: skip
    # The level of the last day and a half, without the most recent hours. An instrument that
    # has been getting slower for days is a different finding.
    before = np.maximum(trailing(ones, 24, 12), 1)
    recent = np.maximum(trailing(excess, 24, 12) / before, 0)

    def look(window: int) -> dict[str, Floats]:
        seen = trailing(ones, window)
        n = np.maximum(seen, 1)
        mean = trailing(excess, window) / n
        error = np.sqrt(trailing(variance, window) / n**2 + 0.03**2)
        return {
            # One slow test alone says little about the instrument.
            "score": np.where(seen >= 2, np.clip((mean - recent) / error, 0, HIGHEST), 0),
            "observed": trailing(minutes, window) / n,
            "expected": np.maximum(trailing(usual, window) / n, 1e-9),
            "effect": np.exp(mean - recent),
            "window": np.array(float(window)),
            "runs": seen,
        }

    return _signal(
        Category.TURNAROUND_TIME, data.instruments, config.turnaround_time,
        [look(window) for window in (2, 6)],
    )  # fmt: skip


def performance_degradation(data: Observations, runs: RunTimes, config: DetectionConfig) -> Signal:
    """An instrument that was slower than usual on each of the last two full days."""
    places, days = len(data.instruments), data.hours // DAY
    middle, error = np.zeros((places, days)), np.full((places, days), np.inf)
    day = np.ceil(runs.ended / DAY).astype(np.int64) - 1
    order = np.lexsort((day, runs.instrument))
    key = (runs.instrument * (days + 1) + day)[order]
    edges = np.flatnonzero(np.diff(key, prepend=-1, append=-1))
    for begin, end in zip(edges[:-1].tolist(), edges[1:].tolist(), strict=True):
        place, d = divmod(int(key[begin]), days + 1)
        if d < days and end - begin >= 5:
            part = order[begin:end]
            middle[place, d] = np.median(runs.excess[part])
            noise = 1.2533 * runs.spread[part].mean() / np.sqrt(end - begin)
            error[place, d] = np.hypot(noise, 0.015)
    score = np.clip(middle / error, 0, HIGHEST)
    both = np.zeros((places, days + 1))
    effect = np.ones((places, days + 1))
    both[:, 2:] = np.minimum(score[:, 1:], score[:, :-1])
    effect[:, 2:] = np.exp(np.minimum(middle[:, 1:], middle[:, :-1]))
    held = np.arange(data.hours + 1) // DAY  # A full day is judged when it ends.
    ones = _sums(runs, np.ones_like(runs.usual), places, data.hours)
    usual = trailing(_sums(runs, runs.usual, places, data.hours), 2 * DAY)
    usual /= np.maximum(trailing(ones, 2 * DAY), 1)
    return Signal(
        Category.PERFORMANCE_DEGRADATION, data.instruments, config.performance_degradation,
        score=both[:, held], observed=usual * effect[:, held], expected=usual,
        effect=effect[:, held], window=np.full_like(usual, 2 * DAY),
    )  # fmt: skip


# Rates: exact binomial probabilities

BLOCKS = 7


def _rate(
    count: Floats, trials: Floats, windows: tuple[int, ...], config: DetectionConfig, lag: int = 0
) -> list[dict[str, Floats]]:
    # Cut the past into blocks and take the median of their rates. A week of trouble then does
    # not become the new normal, as it would in one average.
    length = config.baseline_days * DAY // BLOCKS
    skips = [DAY + lag + length * block for block in range(BLOCKS)]
    k = np.stack([trailing(count, length, skip) for skip in skips])
    n = np.stack([trailing(trials, length, skip) for skip in skips])

    def middle(events: Floats, of: Floats) -> Floats:
        rates = np.where(of > 0, events / np.maximum(of, 1), np.nan)
        rates[0] = np.where(np.isnan(rates).all(axis=0), 0, rates[0])
        return np.asarray(np.nanmedian(rates, axis=0))

    # A quiet instrument may not have had a single failure yet, which does not mean that its
    # rate is zero. Its own rate is blended with that of all places, by how much is known.
    everywhere = np.maximum(middle(k.sum(axis=1), n.sum(axis=1)), 0.001)
    own = n.sum(axis=0)
    weight = own / (own + config.prior_events / everywhere)
    usual = weight * middle(k, n) + (1 - weight) * everywhere

    def look(window: int) -> dict[str, Floats]:
        seen, of = trailing(count, window, lag), trailing(trials, window, lag)
        rate = seen / np.maximum(of, 1)
        return {
            "score": z_of_count(seen, of, usual), "observed": rate, "expected": usual,
            "effect": rate / usual, "window": np.array(float(window)), "count": seen, "of": of,
        }  # fmt: skip

    return [look(w) for w in windows]


def failure_rate(data: Observations, config: DetectionConfig) -> Signal:
    places = len(data.instruments)
    failed = per_hour(data.ended[data.failed], data.instrument[data.failed], places, data.hours)
    ended = per_hour(data.ended, data.instrument, places, data.hours)
    return _signal(
        Category.FAILURE_RATE, data.instruments, config.failure_rate,
        _rate(failed, ended, (4, 12), config),
    )  # fmt: skip


def rejection_rate(data: Observations, config: DetectionConfig) -> Signal:
    places = len(data.departments)
    rejected = per_hour(data.rejected, data.rejected_department, places, data.hours)
    arrived = per_hour(data.arrived, data.department, places, data.hours)
    # A rejected row is dated by its arrival but was sent when the test ended. The most recent
    # hours are left out, because on that day their rejections would not have been known yet.
    signal = _signal(
        Category.REJECTION_RATE, data.departments, config.rejection_rate,
        _rate(rejected, arrived + rejected, (4, 12), config, lag=config.reporting_lag_hours),
    )  # fmt: skip
    signal.lag = config.reporting_lag_hours
    return signal


def measurement_shift(data: Observations, config: DetectionConfig) -> list[Signal]:
    """More quality control warnings than usual, on one instrument or on all of a department.

    If every instrument is affected, the likely cause is something they share, such as a new
    reagent batch.
    """
    done = ~data.failed & ~np.isnan(data.ended)

    def signal(place: Ints, places: tuple[Place, ...]) -> tuple[Signal, Floats]:
        flagged = per_hour(
            data.ended[done & data.flagged], place[done & data.flagged], len(places), data.hours
        )
        checked = per_hour(data.ended[done], place[done], len(places), data.hours)
        values = _rate(flagged, checked, (24, 72), config)
        found = _signal(Category.MEASUREMENT_SHIFT, places, config.measurement_shift, values)
        return found, (trailing(flagged, 72) + 1) / (trailing(checked, 72) + 20) / found.expected

    single, ratios = signal(data.instrument, data.instruments)
    whole, _ = signal(data.department, data.departments)
    shared = (
        np.stack([ratios[data.parent == d].min(axis=0) for d in range(len(data.departments))])
        >= 1.6
    )
    whole.score = np.where(shared, whole.score, NOT_HERE)
    single.score = np.where(shared[data.parent], NOT_HERE, single.score)
    return [single, whole]


# Outage: how long the other instruments have been working without this one


def instrument_outage(data: Observations, config: DetectionConfig) -> Signal:
    places, hours = len(data.instruments), data.hours
    score, streak, usual, idle = (np.zeros((places, hours + 1)) for _ in range(4))
    ticks = np.arange(hours + 1)
    running = np.flatnonzero(~np.isnan(data.started))
    running = running[np.argsort(data.started[running], kind="stable")]
    for place in range(places):
        here = running[data.department[running] == data.parent[place]]
        mine = data.instrument[here] == place
        times = data.started[here]
        own = np.flatnonzero(mine)
        if len(own) < 2 or mine.all():
            continue
        gaps = np.diff(own) - 1  # starts on other instruments between two of its own
        total = np.concatenate([[0], np.cumsum(gaps)])
        so_far = np.searchsorted(times, ticks, side="right")  # starts of the department
        own_so_far = np.searchsorted(own, so_far)
        last = own[np.maximum(own_so_far - 1, 0)]
        since = np.where(own_so_far > 0, so_far - 1 - last, 0)
        done = np.maximum(own_so_far - 1, 0)
        old = np.concatenate([np.zeros(DAY, np.int64), done[:-DAY]]) if hours > DAY else done * 0
        start = config.baseline_days * DAY
        older = np.concatenate([np.zeros(start, np.int64), old[:-start]])[: hours + 1]
        n = np.maximum(old - older, 1)
        mean = (total[old] - total[older] + 1) / n
        chance = mean / (1 + mean)  # that one more start goes to another instrument
        score[place] = np.minimum(z_of_tail(chance**since), HIGHEST)
        streak[place], usual[place] = since, mean
        idle[place] = np.where(own_so_far > 0, ticks - times[last], 0)
    return Signal(
        Category.INSTRUMENT_OUTAGE, data.instruments, config.instrument_outage,
        score=score, observed=streak, expected=usual, effect=idle, window=np.maximum(idle, 0.1),
    )  # fmt: skip


def detect(data: Observations, config: DetectionConfig) -> list[Signal]:
    runs = run_times(data, config)
    return [
        workload(data, config),
        queue_length(data, config),
        turnaround_time(data, runs, config),
        performance_degradation(data, runs, config),
        failure_rate(data, config),
        rejection_rate(data, config),
        *measurement_shift(data, config),
        instrument_outage(data, config),
    ]
