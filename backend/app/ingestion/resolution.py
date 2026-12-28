"""Compare a valid record with what is already known under the same identifiers."""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum, auto

from app.ingestion.validation import Problem, Reason, Record
from app.models.results import ProcessingStatus


class Verdict(Enum):
    NEW = auto()
    UPDATE = auto()  # the same test, further along than before
    DUPLICATE = auto()  # nothing in it is new


@dataclass(frozen=True, slots=True)
class SampleFacts:
    """What all rows of one sample must agree on."""

    laboratory_id: int
    collected_at: datetime
    arrived_at: datetime


@dataclass(frozen=True, slots=True)
class BatchFacts:
    laboratory_id: int
    department_id: int


@dataclass(slots=True)
class Known:
    """Everything already accepted that a batch refers to, from the database and the batch."""

    records: dict[str, Record]
    samples: dict[str, SampleFacts]
    reagent_batches: dict[str, BatchFacts]


STAGE = {
    ProcessingStatus.QUEUED: 0,
    ProcessingStatus.IN_PROGRESS: 1,
    ProcessingStatus.COMPLETED: 2,
    ProcessingStatus.FAILED: 2,
}
IDENTITY = (
    "sample_id", "laboratory_id", "department_id", "test_definition_id", "collected_at",
    "arrived_at",
)  # fmt: skip
SET_AT_START = ("instrument_id", "reagent_batch", "started_at")


def _continues(earlier: Record, later: Record) -> bool:
    """Whether `later` can be the same test at a later stage."""
    if STAGE[later.status] <= STAGE[earlier.status]:
        return False
    fixed: tuple[str, ...] = IDENTITY
    if earlier.status is not ProcessingStatus.QUEUED:
        fixed += SET_AT_START
    return all(getattr(earlier, name) == getattr(later, name) for name in fixed)


def resolve(record: Record, known: Known) -> Verdict | Problem:
    """Classify a record. If it is accepted, it becomes known to the records after it.

    The first version of a record wins, because nothing shows which of two is right. The
    exception is progress: a feed may send a test while it waits and again when it is done.
    """
    previous = known.records.get(record.record_id)
    if previous is not None:
        # The source may repeat a record in another unit or time zone. That is no difference.
        if replace(previous, converted_from=record.converted_from) == record:
            return Verdict.DUPLICATE
        if _continues(record, previous):
            return Verdict.DUPLICATE  # An older snapshot that arrived late.
        if not _continues(previous, record):
            return Problem(Reason.CONFLICTING_DUPLICATE, "record_id")

    sample = SampleFacts(record.laboratory_id, record.collected_at, record.arrived_at)
    if known.samples.get(record.sample_id, sample) != sample:
        return Problem(Reason.SAMPLE_CONFLICT, "sample_id")
    batch = BatchFacts(record.laboratory_id, record.department_id)
    if record.reagent_batch and known.reagent_batches.get(record.reagent_batch, batch) != batch:
        return Problem(Reason.WRONG_LOCATION, "reagent_batch_id")

    known.records[record.record_id] = record
    known.samples[record.sample_id] = sample
    if record.reagent_batch:
        known.reagent_batches[record.reagent_batch] = batch
    return Verdict.NEW if previous is None else Verdict.UPDATE
