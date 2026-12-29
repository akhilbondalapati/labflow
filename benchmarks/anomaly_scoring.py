"""Compares alerts with the answer key, by the rules in docs/ANOMALY_DETECTION.md.

Only this file reads the answer key. The methods never see what it returns.
"""

import csv
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from app.anomaly_detection.alerts import episodes
from app.anomaly_detection.detectors import Signal
from app.anomaly_detection.observations import NONE, Bools, Observations, Place
from app.models.analysis import Category

# Which simulated anomalies can cause which alert.
CAUSES: dict[Category, frozenset[str]] = {
    Category.WORKLOAD: frozenset({"workload_spike"}),
    Category.QUEUE_LENGTH: frozenset({
        "workload_spike", "processing_slowdown", "instrument_outage", "performance_degradation",
    }),
    Category.TURNAROUND_TIME: frozenset({"processing_slowdown"}),
    Category.PERFORMANCE_DEGRADATION: frozenset({"performance_degradation"}),
    Category.FAILURE_RATE: frozenset({"error_burst", "performance_degradation"}),
    Category.REJECTION_RATE: frozenset({"rejection_surge"}),
    Category.MEASUREMENT_SHIFT: frozenset({"measurement_drift", "reagent_shift"}),
    Category.INSTRUMENT_OUTAGE: frozenset({"instrument_outage"}),
}  # fmt: skip
KINDS = tuple(sorted(frozenset().union(*CAUSES.values())))
LASTING = {Category.PERFORMANCE_DEGRADATION, Category.MEASUREMENT_SHIFT}
SMALLEST = 10  # affected records


def tolerance(category: Category) -> int:
    """Hours after the end of an anomaly in which an alert still counts."""
    return 72 if category in LASTING else 6


@dataclass(frozen=True)
class Anomaly:
    """One simulated anomaly. Times are hours since the origin of the observations."""

    id: str
    kind: str
    department: int
    instrument: int  # NONE if it affects the whole department
    start: float
    end: float
    size: int  # affected records


@dataclass(frozen=True)
class Raised:
    """The part of an alert that is scored."""

    category: Category
    department: int
    instrument: int  # NONE if it names only the department
    hour: int
    end: int  # the hour from which it was over


def read_answer_key(path: Path, data: Observations, dataset: str = "") -> list[Anomaly]:
    departments = {(p.laboratory, p.department): i for i, p in enumerate(data.departments)}
    instruments = {p.instrument: i for i, p in enumerate(data.instruments)}

    def hour(text: str) -> float:
        return (datetime.fromisoformat(text) - data.origin).total_seconds() / 3600

    with path.open(newline="") as file:
        return [
            Anomaly(
                id=dataset + row["episode_id"],
                kind=row["kind"],
                department=departments[row["laboratory_id"], row["department"]],
                instrument=instruments[row["instrument_id"]] if row["instrument_id"] else NONE,
                start=hour(row["started_at"]),
                end=hour(row["ended_at"]),
                size=int(row["records_affected"]),
            )
            for row in csv.DictReader(file)
        ]


def alerts_of(signal: Signal, ready: dict[Place, float], data: Observations) -> list[Raised]:
    whole = signal.places == data.departments
    return [
        Raised(
            signal.category,
            department=place if whole else int(data.parent[place]),
            instrument=NONE if whole else place,
            hour=int(found[0]),
            end=data.hours + 1 if end is None else end,
        )
        for place, found, end in episodes(signal, ready)
    ]


def explains(anomaly: Anomaly, alert: Raised) -> bool:
    return (
        anomaly.kind in CAUSES[alert.category]
        and anomaly.department == alert.department
        and (
            NONE in (anomaly.instrument, alert.instrument) or anomaly.instrument == alert.instrument
        )
        and anomaly.start <= alert.hour <= anomaly.end + tolerance(alert.category)
    )


@dataclass
class Tally:
    """Counts that can be added up, over categories as well as over datasets."""

    correct: Counter[str] = field(default_factory=Counter)  # alerts by category
    false: Counter[str] = field(default_factory=Counter)
    repeated: Counter[str] = field(default_factory=Counter)
    anomalies: dict[str, str] = field(default_factory=dict)  # the kind of each, by its ID
    found: dict[str, float] = field(default_factory=dict)  # hours until the first alert, by ID

    def __add__(self, other: "Tally") -> "Tally":
        found = dict(self.found)
        for anomaly, delay in other.found.items():
            found[anomaly] = min(delay, found.get(anomaly, delay))
        return Tally(
            self.correct + other.correct,
            self.false + other.false,
            self.repeated + other.repeated,
            self.anomalies | other.anomalies,
            found,
        )

    @property
    def precision(self) -> float:
        """Of the alerts, how many point to an anomaly. Repeats count for neither side."""
        return _share(self.correct.total(), self.correct.total() + self.false.total())

    @property
    def strict_precision(self) -> float:
        """The same, if every repeated alert were a false one."""
        alerts = self.correct.total() + self.false.total() + self.repeated.total()
        return _share(self.correct.total(), alerts)

    @property
    def recall(self) -> float:
        return _share(len(self.found), len(self.anomalies))

    @property
    def f1(self) -> float:
        return f1(self.precision, self.recall)


def f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _share(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def judge(
    alerts: Iterable[Raised],
    anomalies: Sequence[Anomaly],
    period: tuple[int, int],
    smallest: int = 0,
) -> Tally:
    """Score the anomalies that start in a period, and the alerts that are raised in it.

    An alert for a real anomaly that does not count, because it is too small or began before the
    period, is neither correct nor false. One alert is credited to one anomaly.
    """
    begin, end = period
    counted = [a for a in anomalies if begin <= a.start < end and a.size >= smallest]
    tally = Tally(anomalies={a.id: a.kind for a in counted})
    credited: set[tuple[str, Category]] = set()
    for alert in sorted(alerts, key=lambda a: a.hour):
        if not begin <= alert.hour < end:
            continue
        causes = [a for a in anomalies if explains(a, alert)]
        eligible = [a for a in causes if a.id in tally.anomalies]
        new = [a for a in eligible if (a.id, alert.category) not in credited]
        if new:
            tally.correct[alert.category.value] += 1
            credited.add((new[0].id, alert.category))
            tally.found.setdefault(new[0].id, alert.hour - new[0].start)
        elif eligible:
            tally.repeated[alert.category.value] += 1
        elif not causes:
            tally.false[alert.category.value] += 1
    return tally


def trouble(signal: Signal, anomalies: Sequence[Anomaly], data: Observations, after: int) -> Bools:
    """The hours (up to `after` hours later) in which some anomaly could cause this alert."""
    marked = np.zeros(signal.score.shape, dtype=bool)
    whole = signal.places == data.departments
    parent = np.arange(len(signal.places)) if whole else data.parent
    for a in anomalies:
        if a.kind in CAUSES[signal.category]:
            here = parent == a.department
            if not whole and a.instrument != NONE:
                here &= np.arange(len(parent)) == a.instrument
            begin = max(int(np.ceil(a.start)), 0)
            marked[here, begin : int(a.end + after) + 1] = True
    return marked


def open_hours(signal: Signal, alerts: Iterable[Raised]) -> Bools:
    """The hours in which an alert of this signal was open."""
    marked = np.zeros(signal.score.shape, dtype=bool)
    for alert in alerts:
        place = alert.department if alert.instrument == NONE else alert.instrument
        marked[place, alert.hour : alert.end] = True
    return marked
