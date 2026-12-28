"""Validation rules: what is refused, with which reason, and what is deliberately accepted."""

from datetime import UTC, datetime

import pytest

from app.ingestion.catalog import Catalog, Place, Test
from app.ingestion.validation import (
    Problem,
    Reason,
    Record,
    find_origin,
    parse_number,
    parse_time,
    validate,
)
from app.models.results import ProcessingStatus

CATALOG = Catalog(
    laboratories={"LAB-01": 1, "LAB-02": 2},
    departments={"clinical chemistry": 1, "hematology": 2},
    instruments={
        "LAB-01-CHE-01": Place(11, 1, 1),
        "LAB-01-HEM-01": Place(12, 1, 2),
        "LAB-02-CHE-01": Place(21, 2, 1),
    },
    tests={
        "GLU": Test(5, 1, {"mg/dL": 1.0, "mmol/L": 18.016}, "mg/dL"),
        "HGB": Test(6, 2, {"g/dL": 1.0}, "g/dL"),
    },
)
COMPLETED = {
    "record_id": "REC-1", "sample_id": "SMP-1", "laboratory_id": "LAB-01",
    "department": "clinical chemistry", "instrument_id": "LAB-01-CHE-01",
    "test_category": "Metabolic", "test_type": "GLU", "collected_at": "2026-03-02T07:30:00Z",
    "arrived_at": "2026-03-02T08:00:00Z", "started_at": "2026-03-02T08:05:00Z",
    "completed_at": "2026-03-02T08:13:00Z", "result_value": "92", "unit": "mg/dL",
    "reference_low": "70", "reference_high": "99", "processing_status": "completed",
    "qc_status": "pass", "instrument_status": "ok", "reagent_batch_id": "RB-1",
}  # fmt: skip
EMPTY_IN = {
    "completed": (),
    "failed": ("result_value", "qc_status"),
    "in_progress": ("result_value", "qc_status", "completed_at"),
    "queued": ("result_value", "qc_status", "completed_at", "started_at", "instrument_id",
               "instrument_status", "reagent_batch_id"),
}  # fmt: skip


def row(status: str = "completed", **changes: str) -> dict[str, str]:
    empty = dict.fromkeys(EMPTY_IN[status], "")
    return COMPLETED | {"processing_status": status} | empty | changes


def accepted(values: dict[str, str]) -> Record:
    result = validate(values, CATALOG)
    assert isinstance(result, Record), result
    return result


def refused(values: dict[str, str]) -> list[tuple[str, str | None]]:
    result = validate(values, CATALOG)
    assert isinstance(result, list)
    return [(p.reason.value, p.field) for p in result]


def test_a_completed_row_becomes_a_typed_record() -> None:
    record = accepted(row())
    assert (record.laboratory_id, record.department_id, record.instrument_id) == (1, 1, 11)
    assert record.completed_at == datetime(2026, 3, 2, 8, 13, tzinfo=UTC)
    assert (record.value, record.converted_from) == (92.0, None)


@pytest.mark.parametrize("status", EMPTY_IN)
def test_each_status_needs_its_own_fields(status: str) -> None:
    assert accepted(row(status)).status is ProcessingStatus(status)
    optional = {"test_category", "reference_low", "reference_high"}
    for name in COMPLETED.keys() - optional - set(EMPTY_IN[status]):
        assert ("missing_field", name) in refused(row(status) | {name: ""})
    for name in EMPTY_IN[status]:
        assert refused(row(status) | {name: COMPLETED[name]}) == [("unexpected_field", name)]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"record_id": "R" * 101}, ("invalid_identifier", "record_id")),
        ({"sample_id": "S\x001"}, ("invalid_identifier", "sample_id")),
        ({"reagent_batch_id": "\ud800"}, ("invalid_identifier", "reagent_batch_id")),
        ({"processing_status": "done"}, ("invalid_status", "processing_status")),
        ({"qc_status": "PASS"}, ("invalid_status", "qc_status")),
        ({"instrument_status": "?"}, ("invalid_status", "instrument_status")),
        ({"collected_at": "2026-02-30T08:00:00Z"}, ("invalid_timestamp", "collected_at")),
        ({"result_value": "ERR"}, ("invalid_number", "result_value")),
        ({"laboratory_id": "LAB-1"}, ("unknown_laboratory", "laboratory_id")),
        ({"department": "Hematology"}, ("unknown_department", "department")),
        ({"instrument_id": "LAB-01-CHE-1"}, ("unknown_instrument", "instrument_id")),
        ({"test_type": "GLUC"}, ("unknown_test", "test_type")),
        ({"unit": "g/dL"}, ("unknown_unit", "unit")),
        ({"laboratory_id": "LAB-02"}, ("wrong_location", "instrument_id")),
        ({"instrument_id": "LAB-01-HEM-01"}, ("wrong_location", "instrument_id")),
        ({"test_type": "HGB", "unit": "g/dL"}, ("wrong_location", "test_type")),
        ({"collected_at": "2026-03-02T08:00:01Z"}, ("event_order", "arrived_at")),
        ({"arrived_at": "2026-03-02T08:05:01Z"}, ("event_order", "started_at")),
        ({"completed_at": "2026-03-02T08:05:00Z"}, ("impossible_duration", "completed_at")),
        ({"completed_at": "2026-03-02T08:04:00Z"}, ("impossible_duration", "completed_at")),
        ({"completed_at": "2026-03-03T08:05:01Z"}, ("impossible_duration", "completed_at")),
        ({"result_value": "1e308", "unit": "mmol/L"}, ("invalid_number", "result_value")),
    ],
)
def test_one_wrong_field_gives_exactly_one_reason(
    changes: dict[str, str], expected: tuple[str, str]
) -> None:
    assert refused(row(**changes)) == [expected]


def test_every_problem_is_reported_with_the_most_basic_first() -> None:
    values = row(sample_id="", started_at="N/A", result_value="ERR", unit="??")
    assert refused(values) == [
        ("missing_field", "sample_id"),
        ("invalid_timestamp", "started_at"),
        ("invalid_number", "result_value"),
        ("unknown_unit", "unit"),
    ]


def test_every_reason_has_a_test() -> None:
    """The remaining codes are tested with the readers and with the pipeline."""
    here = {"missing_field", "unexpected_field"}
    marks = test_one_wrong_field_gives_exactly_one_reason.pytestmark  # type: ignore[attr-defined]
    here |= {expected[0] for _, expected in marks[0].args[1]}
    elsewhere = {
        "malformed_row", "invalid_encoding", "row_too_long", "conflicting_duplicate",
        "sample_conflict",
    }  # fmt: skip
    assert here | elsewhere == set(Reason)


@pytest.mark.parametrize("value", ["0.1", "9999", "0", "1.2e3"])
def test_results_outside_the_reference_range_are_accepted(value: str) -> None:
    assert accepted(row(result_value=value)).value == float(value)


def test_a_reference_range_in_the_row_is_not_needed_or_compared() -> None:
    accepted(row(reference_low="", reference_high="", test_category=""))
    accepted(row(reference_low="1", reference_high="2"))


def test_other_units_are_converted_and_remembered() -> None:
    record = accepted(row(result_value="5.0", unit="mmol/L"))
    assert record.value == pytest.approx(90.08)  # 5.0 mmol/L of glucose is about 90 mg/dL.
    assert record.converted_from == "mmol/L"
    assert accepted(row("queued", unit="mmol/L")).converted_from is None  # Nothing to convert.


def test_other_time_zones_become_utc() -> None:
    record = accepted(row(arrived_at="2026-03-02T03:00:00-05:00"))
    assert record == accepted(row())


@pytest.mark.parametrize(
    "text",
    ["", "N/A", "0000-00-00T00:00:00Z", "2026-13-41T08:00:00Z", "2026-03-02",
     "2026-03-02T08:00:00", "1772438400", "0001-01-01T00:00:00+02:00"],
)  # fmt: skip
def test_unusable_or_ambiguous_times(text: str) -> None:
    assert parse_time(text) is None


@pytest.mark.parametrize("text", ["", "nan", "inf", "-Infinity", "1_000", "1,5", "1e999", "0x1F"])
def test_unusable_numbers(text: str) -> None:
    assert parse_number(text) is None


def test_the_origin_of_a_refused_row_is_kept_when_readable() -> None:
    origin = find_origin(row(arrived_at="N/A"), CATALOG)
    assert (origin.laboratory_id, origin.department_id) == (1, 1)
    assert origin.occurred_at == datetime(2026, 3, 2, 7, 30, tzinfo=UTC)
    nothing = find_origin({}, CATALOG)
    assert (nothing.laboratory_id, nothing.department_id, nothing.occurred_at) == (None, None, None)
    assert Problem(Reason.MALFORMED_ROW).field is None
