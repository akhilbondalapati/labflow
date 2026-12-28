"""Decide whether a row is a usable record, and say exactly why if it is not.

The rules ask "could this have happened?", not "is this normal?". A result far outside its
reference range is unusual but possible, so it is accepted.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from app.ingestion.catalog import Catalog
from app.models.results import InstrumentStatus, ProcessingStatus, QcStatus


class Reason(StrEnum):
    """Why a row was refused. Stored in the database, so a code must never change meaning."""

    # The row cannot be read. These match sources.RowProblem.
    MALFORMED_ROW = "malformed_row"
    INVALID_ENCODING = "invalid_encoding"
    ROW_TOO_LONG = "row_too_long"
    # One field is wrong.
    MISSING_FIELD = "missing_field"
    UNEXPECTED_FIELD = "unexpected_field"  # such as a result for a test that has not started
    INVALID_IDENTIFIER = "invalid_identifier"
    INVALID_STATUS = "invalid_status"
    INVALID_TIMESTAMP = "invalid_timestamp"
    INVALID_NUMBER = "invalid_number"
    # A field names something the catalog does not have.
    UNKNOWN_LABORATORY = "unknown_laboratory"
    UNKNOWN_DEPARTMENT = "unknown_department"
    UNKNOWN_INSTRUMENT = "unknown_instrument"
    UNKNOWN_TEST = "unknown_test"
    UNKNOWN_UNIT = "unknown_unit"
    # Each field is fine alone, but not together.
    WRONG_LOCATION = "wrong_location"  # belongs to another laboratory or department
    EVENT_ORDER = "event_order"
    IMPOSSIBLE_DURATION = "impossible_duration"
    # The row contradicts an earlier one.
    CONFLICTING_DUPLICATE = "conflicting_duplicate"
    SAMPLE_CONFLICT = "sample_conflict"


@dataclass(frozen=True, slots=True)
class Problem:
    reason: Reason
    field: str | None = None


@dataclass(frozen=True, slots=True)
class Record:
    """A valid row, with catalog ids, UTC times and the test's own unit."""

    record_id: str
    sample_id: str
    laboratory_id: int
    department_id: int
    test_definition_id: int
    collected_at: datetime
    arrived_at: datetime
    status: ProcessingStatus
    instrument_id: int | None = None
    reagent_batch: str | None = None
    instrument_status: InstrumentStatus | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    value: float | None = None
    qc_status: QcStatus | None = None
    converted_from: str | None = None


ALWAYS = (
    "record_id", "sample_id", "laboratory_id", "department", "test_type", "collected_at",
    "arrived_at", "unit", "processing_status",
)  # fmt: skip
ONCE_STARTED = ("instrument_id", "reagent_batch_id", "instrument_status", "started_at")
ONCE_ENDED = ("completed_at",)
WITH_RESULT = ("result_value", "qc_status")
# Which of the fields above a status needs. The others must be empty.
BY_STATUS = {
    ProcessingStatus.QUEUED: (),
    ProcessingStatus.IN_PROGRESS: ONCE_STARTED,
    ProcessingStatus.FAILED: ONCE_STARTED + ONCE_ENDED,
    ProcessingStatus.COMPLETED: ONCE_STARTED + ONCE_ENDED + WITH_RESULT,
}
VARYING = ONCE_STARTED + ONCE_ENDED + WITH_RESULT

IDENTIFIERS = ("record_id", "sample_id", "reagent_batch_id")
TIMES = ("collected_at", "arrived_at", "started_at", "completed_at")
STATUSES: dict[str, type[StrEnum]] = {
    "processing_status": ProcessingStatus,
    "qc_status": QcStatus,
    "instrument_status": InstrumentStatus,
}
MAX_IDENTIFIER = 100
MAX_RUN_TIME = timedelta(days=1)


def parse_time(text: str) -> datetime | None:
    """A moment in UTC. A time without a zone is refused, because any guess could be wrong."""
    try:
        moment = datetime.fromisoformat(text)
        return moment.astimezone(UTC) if moment.tzinfo else None
    except (ValueError, OverflowError):
        return None


def parse_number(text: str) -> float | None:
    try:
        number = float(text)
    except ValueError:
        return None
    # Python also accepts "nan", "inf" and "1_000".
    return number if math.isfinite(number) and "_" not in text else None


def validate(row: Mapping[str, str], catalog: Catalog) -> Record | list[Problem]:
    """Return a record, or every problem that can be found, with the most basic ones first."""
    problems: list[Problem] = []
    given = {name: value for name, value in row.items() if value}

    def refuse(reason: Reason, name: str) -> None:
        problems.append(Problem(reason, name))

    # Presence. Only an empty value counts as missing: "NA" is the code of the sodium test.
    status_text = given.get("processing_status", "")
    known_status = status_text in ProcessingStatus
    needed = BY_STATUS[ProcessingStatus(status_text)] if known_status else ()
    for name in ALWAYS + needed:
        if name not in given:
            refuse(Reason.MISSING_FIELD, name)
    if known_status:
        for name in VARYING:
            if name in given and name not in needed:
                refuse(Reason.UNEXPECTED_FIELD, name)

    # Form
    for name in IDENTIFIERS:
        identifier = given.get(name, "")
        if len(identifier) > MAX_IDENTIFIER or not identifier.isprintable():
            refuse(Reason.INVALID_IDENTIFIER, name)
    for name, allowed in STATUSES.items():
        if name in given and given[name] not in allowed:
            refuse(Reason.INVALID_STATUS, name)
    times: dict[str, datetime] = {}
    for name in TIMES:
        if name in given:
            if moment := parse_time(given[name]):
                times[name] = moment
            else:
                refuse(Reason.INVALID_TIMESTAMP, name)
    value = None
    if "result_value" in given and (value := parse_number(given["result_value"])) is None:
        refuse(Reason.INVALID_NUMBER, "result_value")

    # Catalog
    laboratory = catalog.laboratories.get(given.get("laboratory_id", ""))
    if laboratory is None and "laboratory_id" in given:
        refuse(Reason.UNKNOWN_LABORATORY, "laboratory_id")
    department = catalog.departments.get(given.get("department", ""))
    if department is None and "department" in given:
        refuse(Reason.UNKNOWN_DEPARTMENT, "department")
    instrument = catalog.instruments.get(given.get("instrument_id", ""))
    if instrument is None and "instrument_id" in given:
        refuse(Reason.UNKNOWN_INSTRUMENT, "instrument_id")
    test = catalog.tests.get(given.get("test_type", ""))
    if test is None and "test_type" in given:
        refuse(Reason.UNKNOWN_TEST, "test_type")
    unit = given.get("unit", "")
    if test and unit and unit not in test.factors:
        refuse(Reason.UNKNOWN_UNIT, "unit")

    # Consistency
    if instrument and (
        (laboratory is not None and instrument.laboratory_id != laboratory)
        or (department is not None and instrument.department_id != department)
    ):
        refuse(Reason.WRONG_LOCATION, "instrument_id")
    if test and department is not None and test.department_id != department:
        refuse(Reason.WRONG_LOCATION, "test_type")
    collected, arrived, started, completed = (times.get(name) for name in TIMES)
    if collected and arrived and arrived < collected:
        refuse(Reason.EVENT_ORDER, "arrived_at")
    if arrived and started and started < arrived:
        refuse(Reason.EVENT_ORDER, "started_at")
    if started and completed and not timedelta(0) < completed - started <= MAX_RUN_TIME:
        refuse(Reason.IMPOSSIBLE_DURATION, "completed_at")

    # Without problems, none of these can be None. Naming them lets mypy confirm it.
    if problems or not (laboratory and department and test and collected and arrived):
        return problems
    if value is not None:
        value *= test.factors[unit]
        if not math.isfinite(value):
            return [Problem(Reason.INVALID_NUMBER, "result_value")]
    return Record(
        record_id=given["record_id"],
        sample_id=given["sample_id"],
        laboratory_id=laboratory,
        department_id=department,
        test_definition_id=test.id,
        collected_at=collected,
        arrived_at=arrived,
        status=ProcessingStatus(status_text),
        instrument_id=instrument.id if instrument else None,
        reagent_batch=given.get("reagent_batch_id"),
        instrument_status=(
            InstrumentStatus(given["instrument_status"]) if "instrument_status" in given else None
        ),
        started_at=started,
        completed_at=completed,
        value=value,
        qc_status=QcStatus(given["qc_status"]) if "qc_status" in given else None,
        converted_from=unit if value is not None and unit != test.unit else None,
    )


@dataclass(frozen=True, slots=True)
class Origin:
    """What a refused row still reveals about where and when it came from."""

    laboratory_id: int | None
    department_id: int | None
    instrument_id: int | None
    occurred_at: datetime | None


def find_origin(row: Mapping[str, str], catalog: Catalog) -> Origin:
    """Without this, a department that sends damaged rows would not show up in the rates."""
    order = ("arrived_at", "collected_at", "started_at", "completed_at")
    moments = (parse_time(row.get(name, "")) for name in order)
    instrument = catalog.instruments.get(row.get("instrument_id", ""))
    return Origin(
        catalog.laboratories.get(row.get("laboratory_id", "")),
        catalog.departments.get(row.get("department", "")),
        instrument.id if instrument else None,
        next((moment for moment in moments if moment), None),
    )
