"""Ground-truth operational anomalies: what happens, where, when and how strongly."""

from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from labsim.catalog import DEPARTMENTS
from labsim.config import SimulationConfig
from labsim.randomness import stream

HOUR = 3_600
DAY = 24 * HOUR


class Kind(StrEnum):
    WORKLOAD_SPIKE = "workload_spike"
    PROCESSING_SLOWDOWN = "processing_slowdown"
    INSTRUMENT_OUTAGE = "instrument_outage"
    ERROR_BURST = "error_burst"
    REJECTION_SURGE = "rejection_surge"
    PERFORMANCE_DEGRADATION = "performance_degradation"
    MEASUREMENT_DRIFT = "measurement_drift"
    REAGENT_SHIFT = "reagent_shift"


@dataclass(frozen=True)
class Shape:
    hours: tuple[float, float]
    magnitude: tuple[float, float]
    per_instrument: bool
    ramp: bool = False  # grows from nothing to full strength instead of starting at once
    signed: bool = False  # may push results up or down


# Each range deliberately runs from subtle to obvious. They were fixed before any detector
# existed and must not be tuned to make detection scores look better.
SHAPES: dict[Kind, Shape] = {
    # Demand multiplier.
    Kind.WORKLOAD_SPIKE: Shape((4, 10), (1.6, 3.0), per_instrument=False),
    # Run-time multiplier.
    Kind.PROCESSING_SLOWDOWN: Shape((4, 12), (1.4, 3.0), per_instrument=True),
    # The instrument starts no runs. The magnitude is always 1.
    Kind.INSTRUMENT_OUTAGE: Shape((2, 8), (1.0, 1.0), per_instrument=True),
    # Added probability that a run fails.
    Kind.ERROR_BURST: Shape((4, 12), (0.08, 0.35), per_instrument=True),
    # Probability that a record is corrupted on its way out.
    Kind.REJECTION_SURGE: Shape((4, 24), (0.08, 0.35), per_instrument=False),
    # Run-time multiplier reached at the end of the ramp. Failures rise as well.
    Kind.PERFORMANCE_DEGRADATION: Shape((120, 288), (1.3, 2.0), per_instrument=True, ramp=True),
    # Relative result bias reached at the end of the ramp.
    Kind.MEASUREMENT_DRIFT: Shape((120, 288), (0.03, 0.15), True, ramp=True, signed=True),
    # Relative result bias for a whole reagent batch, whose dates set the duration.
    Kind.REAGENT_SHIFT: Shape((0, 0), (0.02, 0.10), per_instrument=False, signed=True),
}


@dataclass(frozen=True)
class Episode:
    id: str
    kind: Kind
    laboratory: int
    department: int
    instrument: int | None  # None means the whole department
    start: int  # seconds from the start of the simulation
    end: int
    magnitude: float

    @property
    def ramp(self) -> bool:
        return SHAPES[self.kind].ramp


@dataclass(frozen=True)
class Batch:
    laboratory: int
    department: int
    number: int
    start: int
    end: int
    bias: float


def plan_batches(config: SimulationConfig) -> list[Batch]:
    """Consecutive reagent batches for each department, each with a small ordinary bias."""
    batches: list[Batch] = []
    low, high = config.operations.batch_days
    for laboratory in range(config.laboratories):
        for department in range(len(DEPARTMENTS)):
            rng = stream(config.seed, "batches", laboratory, department)
            # The batch in use on day one was opened earlier, so changes are not aligned.
            start, number = -int(rng.integers(0, low)) * DAY, 1
            while start < config.days * DAY:
                end = start + int(rng.integers(low, high + 1)) * DAY
                bias = float(rng.normal(0, config.operations.batch_bias_sd))
                batches.append(Batch(laboratory, department, number, start, end, bias))
                start, number = end, number + 1
    return batches


def plan_episodes(config: SimulationConfig, batches: list[Batch]) -> list[Episode]:
    """Choose every episode before anything is simulated.

    - Episodes in one department never overlap and are at least a day apart, so each effect
      has a single known cause.
    - Episodes of one kind are spread over equal slices of the timeline, so a chronological
      split has examples of each kind on both sides. The position inside a slice is random.
    """
    horizon = config.days * DAY
    busy: dict[tuple[int, int], list[tuple[int, int]]] = {}
    planned: list[tuple[Kind, int, int, int | None, int, int, float]] = []

    def is_free(place: tuple[int, int], start: int, end: int) -> bool:
        return all(end + DAY <= s or start >= e + DAY for s, e in busy.get(place, []))

    # The longest kinds are the hardest to fit, so they are placed first.
    for kind in reversed(Kind):
        shape = SHAPES[kind]
        rate = getattr(config.episodes, kind.value) * config.episodes.prevalence
        count = round(rate * config.laboratories * config.days / 30)
        rng = stream(config.seed, "episodes", kind.value)
        for index in range(count):
            slice_start, slice_end = horizon * index // count, horizon * (index + 1) // count
            for _ in range(2_000):
                if kind is Kind.REAGENT_SHIFT:
                    candidates = [b for b in batches if slice_start <= b.start < slice_end]
                    if not candidates:
                        continue
                    batch = candidates[rng.integers(len(candidates))]
                    place = (batch.laboratory, batch.department)
                    start, end = batch.start, min(batch.end, horizon)
                else:
                    place = (
                        int(rng.integers(config.laboratories)),
                        int(rng.integers(len(DEPARTMENTS))),
                    )
                    # Start in working hours: at night there would be nothing to affect.
                    day = int(rng.integers(slice_start // DAY, max(slice_end - 1, 0) // DAY + 1))
                    start = day * DAY + int(rng.uniform(6, 15) * HOUR)
                    end = start + int(rng.uniform(*shape.hours) * HOUR)
                if end <= horizon and is_free(place, start, end):
                    break
            else:
                raise ValueError(
                    f"no room for {count} {kind.value} episodes in {config.days} days: "
                    "simulate a longer period or lower the prevalence"
                )
            busy.setdefault(place, []).append((start, end))
            magnitude = float(rng.uniform(*shape.magnitude))
            if shape.signed and rng.random() < 0.5:
                magnitude = -magnitude
            instrument = (
                int(rng.integers(DEPARTMENTS[place[1]].instruments))
                if shape.per_instrument
                else None
            )
            planned.append((kind, *place, instrument, start, end, round(magnitude, 4)))

    planned.sort(key=lambda p: (p[4], p[1], p[2]))
    return [Episode(f"EP-{i + 1:04d}", *values) for i, values in enumerate(planned)]


def strength(episode: Episode, seconds: np.ndarray) -> np.ndarray:
    """How active an episode is at each time: 0 outside it, up to 1 inside."""
    inside = (seconds >= episode.start) & (seconds < episode.end)
    if not episode.ramp:
        return inside.astype(float)
    return np.where(inside, (seconds - episode.start) / (episode.end - episode.start), 0.0)
