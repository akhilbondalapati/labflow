"""The physical laboratory: demand, queues, instruments and measurements.

Everything here produces correct records of what happened. Corruption is added afterwards,
in faults.py.
"""

import heapq
from dataclasses import dataclass, fields
from typing import Any

import numpy as np
from numpy.typing import NDArray

from labsim.catalog import DEPARTMENTS, HOURLY_PROFILE, Department
from labsim.config import SimulationConfig
from labsim.episodes import DAY, HOUR, Batch, Episode, Kind, plan_batches, plan_episodes, strength
from labsim.randomness import stream

Ints = NDArray[np.int64]
Floats = NDArray[np.float64]

NEVER = -1  # marks a time or an index that does not exist

STATUSES = ("completed", "failed", "in_progress", "queued")
COMPLETED, FAILED, IN_PROGRESS, QUEUED = range(4)
QC_STATUSES = ("pass", "warning", "fail")
INSTRUMENT_STATUSES = ("ok", "warning", "error")


@dataclass
class Records:
    """One entry per test run, as parallel arrays. Times are seconds from the start."""

    laboratory: Ints
    department: Ints
    test: Ints  # index into TESTS
    sample: Ints
    collected: Ints
    arrived: Ints
    started: Ints
    completed: Ints
    instrument: Ints
    batch: Ints  # batch number within the department
    status: Ints
    qc: Ints
    instrument_status: Ints
    value: Floats
    episode: Ints  # index into the episode list: ground truth, never written to the records

    def __len__(self) -> int:
        return len(self.test)

    def take(self, order: Ints | NDArray[np.bool_]) -> "Records":
        return Records(*(getattr(self, f.name)[order] for f in fields(self)))


@dataclass(frozen=True)
class Simulation:
    config: SimulationConfig
    records: Records
    episodes: list[Episode]


def daily_demand(config: SimulationConfig, laboratory: int) -> Floats:
    """Expected samples per day for one laboratory, before Poisson variation."""
    work = config.workload
    day = np.arange(config.days)
    weekday = (config.start.weekday() + day) % 7
    level = np.where(weekday == 5, work.saturday_factor, 1.0)
    level = np.where(weekday == 6, work.sunday_factor, level)
    growth = (1 + work.annual_growth) ** (day / 365)
    noise = stream(config.seed, "demand", laboratory).normal(0, work.daily_noise, config.days)
    return np.asarray(work.samples_per_weekday * level * growth * np.exp(noise))


def _hourly_rates(config: SimulationConfig, laboratory: int, department: Department) -> Floats:
    profile = np.array(HOURLY_PROFILE) / sum(HOURLY_PROFILE)
    daily = daily_demand(config, laboratory) * department.sample_share
    return np.asarray(np.outer(daily, profile).ravel())


def _orders(
    collected: Ints, department: Department, config: SimulationConfig, rng: np.random.Generator
) -> dict[str, Any]:
    """Turn collected samples into individual test orders with their random properties."""
    transport = config.workload.transport_minutes * 60 * rng.lognormal(0, 0.35, len(collected))
    rates = np.array([t.order_rate for t in department.tests])
    ordered = rng.random((len(collected), len(rates))) < rates
    # Every sample needs at least one test. By default it is the most common one.
    ordered[~ordered.any(axis=1), int(rates.argmax())] = True
    sample, test = np.nonzero(ordered)
    n = len(sample)
    medians = np.array([t.median for t in department.tests])
    spreads = np.array([t.spread for t in department.tests])
    minutes = np.array([t.minutes for t in department.tests])
    return {
        "sample": sample,
        "test": test,
        "collected": collected[sample],
        "arrived": (collected + transport.astype(np.int64))[sample],
        "run_time": minutes[test] * 60 * rng.lognormal(0, config.operations.run_time_spread, n),
        "true_value": medians[test] * rng.lognormal(0, spreads[test]),
        "failure_draw": rng.random(n),
        "qc_noise": rng.normal(0, 1, n),
        "flag_draw": rng.random(n),
    }


def _collection_times(
    rates: Floats, hours: Ints, rng: np.random.Generator, weights: Floats | None = None
) -> Ints:
    counts = rng.poisson(rates if weights is None else rates * weights)
    return np.repeat(hours * HOUR, counts) + rng.integers(0, HOUR, int(counts.sum()))


def _down_windows(
    config: SimulationConfig, department: Department, outages: list[Episode]
) -> list[list[tuple[int, int]]]:
    """Per instrument: when it starts no runs, because of maintenance or an outage."""
    windows: list[list[tuple[int, int]]] = []
    first_sunday = (6 - config.start.weekday()) % 7
    length = config.operations.maintenance_minutes * 60
    for index in range(department.instruments):
        # Early on Sundays, staggered so that one instrument is always available.
        offset = (2 + index) * HOUR
        planned = [
            (day * DAY + offset, day * DAY + offset + length)
            for day in range(first_sunday, config.days, 7)
        ]
        failures = [(e.start, e.end) for e in outages if e.instrument == index]
        windows.append(sorted((planned if length else []) + failures))
    return windows


def run_queue(
    arrived: Ints,
    run_time: Floats,
    channels: list[int],
    down: list[list[tuple[int, int]]],
    slow: list[list[Episode]],
) -> tuple[Ints, Ints, Ints]:
    """First come, first served across all channels of a department.

    `arrived` must be sorted. `channels` gives the instrument behind each channel. Each test
    goes to the channel that has been free the longest. Runs in progress finish even if the
    instrument then goes down. Returns the start, end and instrument of every test.
    """
    free = [(0, channel) for channel in range(len(channels))]
    heapq.heapify(free)
    started = np.empty(len(arrived), dtype=np.int64)
    completed = np.empty(len(arrived), dtype=np.int64)
    used = np.empty(len(arrived), dtype=np.int64)
    for i, (arrival, seconds) in enumerate(zip(arrived.tolist(), run_time.tolist(), strict=True)):
        while True:
            free_at, channel = free[0]
            instrument = channels[channel]
            start = max(arrival, free_at)
            resume = next((e for s, e in down[instrument] if s <= start < e), None)
            if resume is None:
                break
            heapq.heapreplace(free, (resume, channel))
        for episode in slow[instrument]:
            if episode.start <= start < episode.end:
                progress = (start - episode.start) / (episode.end - episode.start)
                seconds *= 1 + (episode.magnitude - 1) * (progress if episode.ramp else 1)
        end = start + max(1, round(seconds))
        heapq.heapreplace(free, (end, channel))
        started[i], completed[i], used[i] = start, end, instrument
    return started, completed, used


def _simulate_department(
    config: SimulationConfig,
    laboratory: int,
    department_index: int,
    episodes: list[Episode],
    batches: list[Batch],
) -> Records:
    department = DEPARTMENTS[department_index]
    operations = config.operations
    here = [
        (index, e)
        for index, e in enumerate(episodes)
        if (e.laboratory, e.department) == (laboratory, department_index)
    ]

    def of(*kinds: Kind) -> list[Episode]:
        return [e for _, e in here if e.kind in kinds]

    # Demand. A spike adds samples from its own stream and leaves the ordinary ones as they
    # would have been.
    rates = _hourly_rates(config, laboratory, department)
    hours = np.arange(len(rates))
    rng = stream(config.seed, "orders", laboratory, department.code)
    parts = [_orders(_collection_times(rates, hours, rng), department, config, rng)]
    for spike in of(Kind.WORKLOAD_SPIKE):
        rng = stream(config.seed, "spike", spike.laboratory, spike.department, spike.start)
        overlap = np.minimum((hours + 1) * HOUR, spike.end) - np.maximum(hours * HOUR, spike.start)
        weights = np.clip(overlap / HOUR, 0, 1) * (spike.magnitude - 1)
        times = _collection_times(rates, hours, rng, weights)
        extra = _orders(times, department, config, rng)
        extra["sample"] = extra["sample"] + max(p["sample"].max(initial=-1) for p in parts) + 1
        parts.append(extra)
    orders = {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}

    # A sample still in transit at the end has not reached the laboratory's systems.
    horizon = config.days * DAY
    order = np.lexsort((orders["test"], orders["sample"], orders["arrived"]))
    order = order[orders["arrived"][order] < horizon]
    orders = {key: values[order] for key, values in orders.items()}
    n = len(order)

    # Queueing. Instruments differ slightly in speed, which is normal and not an anomaly.
    per_instrument = department.channels * operations.channel_multiplier
    channels = [i for i in range(department.instruments) for _ in range(per_instrument)]
    slowing = of(Kind.PROCESSING_SLOWDOWN, Kind.PERFORMANCE_DEGRADATION)
    started, completed, instrument = run_queue(
        orders["arrived"],
        orders["run_time"],
        channels,
        _down_windows(config, department, of(Kind.INSTRUMENT_OUTAGE)),
        [[e for e in slowing if e.instrument == i] for i in range(department.instruments)],
    )

    # Failures.
    failure_rate = np.full(n, operations.failure_rate)
    for e in of(Kind.ERROR_BURST):
        failure_rate += (instrument == e.instrument) * strength(e, started) * e.magnitude
    for e in of(Kind.PERFORMANCE_DEGRADATION):
        rise = 0.10 * (e.magnitude - 1)
        failure_rate += (instrument == e.instrument) * strength(e, started) * rise
    failed = orders["failure_draw"] < failure_rate

    # Measurement. Bias moves patient results and quality control in the same direction.
    local = [b for b in batches if (b.laboratory, b.department) == (laboratory, department_index)]
    position = np.searchsorted([b.start for b in local], started, side="right") - 1
    bias = np.array([b.bias for b in local])[position]
    for e in of(Kind.REAGENT_SHIFT):
        bias += strength(e, started) * e.magnitude
    for e in of(Kind.MEASUREMENT_DRIFT):
        bias += (instrument == e.instrument) * strength(e, started) * e.magnitude
    # One quality control draw doubles as the imprecision of the result itself.
    error = bias + orders["qc_noise"] * operations.analytical_cv
    deviation = np.abs(error) / operations.analytical_cv

    # What the laboratory's systems know when the simulated period ends.
    status = np.where(failed, FAILED, COMPLETED)
    status = np.where(completed >= horizon, IN_PROGRESS, status)
    status = np.where(started >= horizon, QUEUED, status)
    assigned = status != QUEUED
    finished = (status == COMPLETED) | (status == FAILED)

    episode = np.full(n, NEVER, dtype=np.int64)
    for index, e in here:
        # A spike acts on collection, an outage on arrival, and a surge on reporting.
        moment = {
            Kind.WORKLOAD_SPIKE: orders["collected"],
            Kind.INSTRUMENT_OUTAGE: orders["arrived"],
            Kind.REJECTION_SURGE: np.minimum(completed, horizon - 1),
        }.get(e.kind, started)
        touched = (moment >= e.start) & (moment < e.end)
        if e.instrument is not None and e.kind is not Kind.INSTRUMENT_OUTAGE:
            touched &= instrument == e.instrument
        episode[touched] = index

    first_test = sum(len(d.tests) for d in DEPARTMENTS[:department_index])
    flags = np.where(orders["flag_draw"] < 0.01, 1, 0)
    return Records(
        laboratory=np.full(n, laboratory),
        department=np.full(n, department_index),
        test=orders["test"] + first_test,
        sample=orders["sample"],
        collected=orders["collected"],
        arrived=orders["arrived"],
        started=np.where(assigned, started, NEVER),
        completed=np.where(finished, completed, NEVER),
        instrument=np.where(assigned, instrument, NEVER),
        batch=np.where(assigned, np.array([b.number for b in local])[position], NEVER),
        status=status,
        qc=np.where(status == COMPLETED, np.digitize(deviation, [2, 3]), NEVER),
        instrument_status=np.where(assigned, np.where(status == FAILED, 2, flags), NEVER),
        value=np.where(status == COMPLETED, orders["true_value"] * (1 + error), np.nan),
        episode=episode,
    )


def simulate(config: SimulationConfig) -> Simulation:
    batches = plan_batches(config)
    episodes = plan_episodes(config, batches)
    parts = [
        _simulate_department(config, laboratory, department, episodes, batches)
        for laboratory in range(config.laboratories)
        for department in range(len(DEPARTMENTS))
    ]
    # Sample numbers were local to each department, so make them unique.
    offset = 0
    for part in parts:
        part.sample = part.sample + offset
        offset = int(part.sample.max(initial=offset - 1)) + 1
    merged = Records(
        *(np.concatenate([getattr(p, f.name) for p in parts]) for f in fields(Records))
    )

    # Identifiers follow collection order, as they would in a laboratory. They must not
    # reveal which samples a spike added.
    merged = merged.take(np.lexsort((merged.test, merged.sample, merged.collected)))
    _, first, inverse = np.unique(merged.sample, return_index=True, return_inverse=True)
    rank = np.empty(len(first), dtype=np.int64)
    rank[np.argsort(first)] = np.arange(len(first))
    merged.sample = rank[inverse]
    return Simulation(config, merged, episodes)
