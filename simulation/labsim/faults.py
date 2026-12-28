"""Data-quality problems: how correct records get damaged on their way to LabFlow."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

import numpy as np

from labsim.catalog import TESTS
from labsim.episodes import DAY, HOUR, Kind
from labsim.randomness import stream
from labsim.simulate import COMPLETED, Ints, Simulation

Row = dict[str, str]


class Outcome(StrEnum):
    """What a correct ingestion pipeline should do with a row."""

    ACCEPT = "accept"
    REJECT = "reject"
    DUPLICATE = "duplicate"


OUTCOMES: dict[str, Outcome] = {
    "duplicate_exact": Outcome.DUPLICATE,
    # Same identifier, different result. There is no way to know which one is right, so the
    # first is kept and the second is rejected for review.
    "duplicate_conflicting": Outcome.REJECT,
    "missing_field": Outcome.REJECT,
    "invalid_timestamp": Outcome.REJECT,
    "event_order": Outcome.REJECT,
    "impossible_duration": Outcome.REJECT,
    "unknown_unit": Outcome.REJECT,
    "non_numeric_result": Outcome.REJECT,
    "truncated_row": Outcome.REJECT,
    "alternative_unit": Outcome.ACCEPT,
    "offset_timestamp": Outcome.ACCEPT,
    "late_delivery": Outcome.ACCEPT,
}
FAULTS = tuple(OUTCOMES)
NO_FAULT = -1
DUPLICATES = ("duplicate_exact", "duplicate_conflicting")
SURGE_FAULTS = ("missing_field", "invalid_timestamp", "non_numeric_result", "truncated_row")

REQUIRED_FIELDS = (
    "record_id", "sample_id", "laboratory_id", "instrument_id", "test_type",
    "collected_at", "completed_at", "result_value", "unit",
)  # fmt: skip
TIME_FIELDS = ("collected_at", "arrived_at", "started_at", "completed_at")
BAD_TIMESTAMPS = ("0000-00-00T00:00:00Z", "2026-13-41T08:00:00Z", "N/A", "2026-02-30T25:61:00Z")
BAD_UNITS = ("units", "g/fL", "??", "mg")
BAD_RESULTS = ("ERR", "---", "#VALUE!", "see note")


@dataclass(frozen=True)
class Delivery:
    """The rows of the output, in the order in which they are sent."""

    record: Ints  # index into the simulated records
    fault: Ints  # index into FAULTS, or NO_FAULT
    sent: Ints  # seconds from the start

    def __len__(self) -> int:
        return len(self.record)


def plan_delivery(simulation: Simulation) -> Delivery:
    """Choose a fault for some records, add duplicate rows and put everything in order.

    A record has at most one fault, so every label has exactly one correct answer. Only
    completed records are damaged, because the others have legitimately empty fields.
    """
    config, records = simulation.config, simulation.records
    rng = stream(config.seed, "faults")
    n = len(records)
    completed = records.status == COMPLETED
    horizon = config.days * DAY

    rates = config.faults.rates()
    edges = np.cumsum([rates[name] for name in FAULTS])
    fault = np.searchsorted(edges, rng.random(n), side="right")
    fault = np.where((fault < len(FAULTS)) & completed, fault, NO_FAULT)
    has_alternative = np.array([bool(t.alternatives) for t in TESTS])[records.test]
    fault[(fault == FAULTS.index("alternative_unit")) & ~has_alternative] = NO_FAULT

    surge_choices = np.array([FAULTS.index(name) for name in SURGE_FAULTS])
    for index, episode in enumerate(simulation.episodes):
        if episode.kind is Kind.REJECTION_SURGE:
            # Each surge has its own stream, so adding one does not move the other faults.
            local = stream(config.seed, "surge", episode.id, episode.start)
            exposed = np.flatnonzero((records.episode == index) & completed)
            hit = exposed[local.random(len(exposed)) < episode.magnitude]
            fault[hit] = local.choice(surge_choices, len(hit))

    # A record is sent when its run ends. Unfinished ones are sent as a final snapshot.
    sent = np.where(records.completed >= 0, records.completed, horizon - 1)
    late = fault == FAULTS.index("late_delivery")
    sent = sent + late * rng.integers(1 * HOUR, 36 * HOUR, n)

    copied = np.flatnonzero(np.isin(fault, [FAULTS.index(name) for name in DUPLICATES]))
    copy_sent = sent[copied] + rng.integers(1, 6 * HOUR, len(copied))
    row_fault = fault.copy()
    row_fault[copied] = NO_FAULT  # The first copy is a good record. Only the second is not.

    record = np.concatenate([np.arange(n), copied])
    row_fault = np.concatenate([row_fault, fault[copied]])
    sent = np.concatenate([sent, copy_sent])
    order = np.argsort(sent, kind="stable")
    return Delivery(record[order], row_fault[order], np.minimum(sent[order], horizon - 1))


def _shift(timestamp: str, **delta: float) -> str:
    moved = datetime.fromisoformat(timestamp) + timedelta(**delta)
    return moved.strftime("%Y-%m-%dT%H:%M:%SZ")


def _missing_field(row: Row, _: int, rng: np.random.Generator) -> str:
    name = str(rng.choice(REQUIRED_FIELDS))
    row[name] = ""
    return name


def _invalid_timestamp(row: Row, _: int, rng: np.random.Generator) -> str:
    name = str(rng.choice(TIME_FIELDS))
    row[name] = str(rng.choice(BAD_TIMESTAMPS))
    return name


def _event_order(row: Row, _: int, rng: np.random.Generator) -> str:
    row["arrived_at"] = _shift(row["collected_at"], minutes=-int(rng.integers(5, 121)))
    return "arrived_at"


def _impossible_duration(row: Row, _: int, rng: np.random.Generator) -> str:
    if rng.random() < 0.5:
        row["completed_at"] = _shift(row["started_at"], minutes=-int(rng.integers(1, 61)))
    else:
        row["completed_at"] = _shift(row["started_at"], days=int(rng.integers(30, 401)))
    return "completed_at"


def _unknown_unit(row: Row, _: int, rng: np.random.Generator) -> str:
    row["unit"] = str(rng.choice(BAD_UNITS))
    return "unit"


def _non_numeric_result(row: Row, _: int, rng: np.random.Generator) -> str:
    row["result_value"] = str(rng.choice(BAD_RESULTS))
    return "result_value"


def _alternative_unit(row: Row, test: int, rng: np.random.Generator) -> str:
    unit, factor = next(iter(TESTS[test].alternatives.items()))
    # Two more digits than the original, so converting back loses nothing that matters.
    row["result_value"] = f"{float(row['result_value']) * factor:.{TESTS[test].decimals + 2}f}"
    row["unit"] = unit
    return "unit"


def _offset_timestamp(row: Row, _: int, rng: np.random.Generator) -> str:
    """The same moments, written in another time zone."""
    zone = timezone(timedelta(hours=int(rng.choice([-5, 1, 2]))))
    for name in TIME_FIELDS:
        row[name] = datetime.fromisoformat(row[name]).astimezone(zone).isoformat()
    return "all timestamps"


def _duplicate_conflicting(row: Row, test: int, rng: np.random.Generator) -> str:
    decimals = TESTS[test].decimals
    # Always at least one step in the last digit, so the two rows really differ.
    changed = float(row["result_value"]) * float(rng.uniform(1.1, 1.5)) + 10**-decimals
    row["result_value"] = f"{changed:.{decimals}f}"
    return "result_value"


# Truncation damages the written line and is applied by the writer. The remaining faults
# change only when a row is sent, or how often.
_EDITS: dict[str, Callable[[Row, int, np.random.Generator], str]] = {
    "missing_field": _missing_field,
    "invalid_timestamp": _invalid_timestamp,
    "event_order": _event_order,
    "impossible_duration": _impossible_duration,
    "unknown_unit": _unknown_unit,
    "non_numeric_result": _non_numeric_result,
    "alternative_unit": _alternative_unit,
    "offset_timestamp": _offset_timestamp,
    "duplicate_conflicting": _duplicate_conflicting,
}


def apply_fault(name: str, row: Row, test: int, rng: np.random.Generator) -> str:
    """Damage a row in place and return the name of the affected field, if there is one."""
    edit = _EDITS.get(name)
    return edit(row, test, rng) if edit else ""
