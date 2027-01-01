"""Reading files: every row comes out once, with its position, whatever is wrong with it."""

import io
import json
import tracemalloc
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.ingestion.sources import (
    FIELDS,
    MAX_ROW_BYTES,
    OPTIONAL_FIELDS,
    RowProblem,
    SourceError,
    SourceFormat,
    SourceRow,
    detect_format,
    read_rows,
)

HEADER = ",".join(FIELDS)


def csv_line(record_id: str, extra: int = 0) -> str:
    return ",".join([record_id, *["x"] * (len(FIELDS) - 1 + extra)])


def read(data: str | bytes, source_format: SourceFormat = SourceFormat.CSV) -> list[SourceRow]:
    raw = data.encode() if isinstance(data, str) else data
    return list(read_rows(io.BytesIO(raw), source_format))


def ids(rows: list[SourceRow]) -> list[tuple[int, str | None, RowProblem | None]]:
    return [(row.line, row.values.get("record_id"), row.problem) for row in rows]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("a.csv", "csv"), ("A.CSV", "csv"), ("a.jsonl", "jsonl"), ("a.ndjson", "jsonl"),
     ("a.json", "json")],
)  # fmt: skip
def test_format_comes_from_the_file_name(name: str, expected: str) -> None:
    assert detect_format(Path(name)) == expected


def test_an_unsupported_format_is_refused() -> None:
    with pytest.raises(SourceError, match=r"a\.xlsx: expected one of"):
        detect_format(Path("a.xlsx"))


# CSV


def test_csv_rows_keep_their_line_number_and_text() -> None:
    rows = read(f"{HEADER}\n{csv_line('A')}\n\n{csv_line('B')}")
    assert ids(rows) == [(2, "A", None), (4, "B", None)]  # Blank lines are not rows.
    assert rows[1].raw == csv_line("B")


def test_csv_accepts_a_byte_order_mark_windows_line_ends_and_padding() -> None:
    rows = read(b"\xef\xbb\xbf" + f"{HEADER}\r\n  A  {csv_line('')}\r\n".encode())
    assert ids(rows) == [(2, "A", None)]


def test_csv_columns_may_come_in_any_order_and_optional_ones_may_be_absent() -> None:
    columns = [f for f in reversed(FIELDS) if f not in OPTIONAL_FIELDS]
    (row,) = read(",".join([*columns, "comment"]) + "\n" + ",".join([*columns, "hello"]))
    assert row.problem is None
    assert all(row.values[name] == name for name in columns)


@pytest.mark.parametrize(
    ("header", "message"),
    [("", "empty"), ("\n\n", "empty"), ("record_id,unit", "lacks columns: sample_id"),
     (f"{HEADER},unit", "repeats columns: unit"), (b"\xff\xfe,x", "header cannot be read")],
)  # fmt: skip
def test_a_file_with_an_unusable_header_is_refused(header: str | bytes, message: str) -> None:
    with pytest.raises(SourceError, match=message):
        read(header)


def test_a_header_cannot_make_the_message_long() -> None:
    names = ",".join(f"{i}{'x' * 1000}" for i in range(10))
    with pytest.raises(SourceError, match=r"repeats columns: 0x+, 1x") as error:
        read(f"{names},{names}")
    assert len(str(error.value)) < 300


@pytest.mark.parametrize("bad", [csv_line("X", -3), csv_line("X", 1), '"X' + csv_line("")])
def test_a_damaged_csv_row_does_not_affect_its_neighbours(bad: str) -> None:
    rows = read(f"{HEADER}\n{csv_line('A')}\n{bad}\n{csv_line('B')}\n")
    assert [row.problem for row in rows] == [None, RowProblem.MALFORMED_ROW, None]
    assert rows[1].raw == bad
    assert rows[2].values["record_id"] == "B"


def test_a_short_csv_row_keeps_the_fields_it_has() -> None:
    (row,) = read(f"{HEADER}\nREC-1,SMP-1,LAB-01")
    assert row.problem is RowProblem.MALFORMED_ROW
    assert row.values == {"record_id": "REC-1", "sample_id": "SMP-1", "laboratory_id": "LAB-01"}


@pytest.mark.parametrize("bad", [b"\xff\xfe", b"a\x00b"])
def test_bytes_that_cannot_be_stored_are_escaped(bad: bytes) -> None:
    rows = read(f"{HEADER}\n".encode() + bad + f"\n{csv_line('B')}".encode())
    assert [row.problem for row in rows] == [RowProblem.INVALID_ENCODING, None]
    assert "\x00" not in rows[0].raw
    assert "\\x" in rows[0].raw


@pytest.mark.parametrize("size", [MAX_ROW_BYTES, MAX_ROW_BYTES * 3 + 5])
def test_an_endless_row_is_cut_off_and_reading_continues(size: int) -> None:
    rows = read(f"{HEADER}\n{'x' * size}\n{csv_line('B')}\n")
    assert ids(rows) == [(2, None, RowProblem.ROW_TOO_LONG), (3, "B", None)]
    assert len(rows[0].raw) == MAX_ROW_BYTES


# JSON


@pytest.mark.parametrize(
    "bad",
    ['{"record_id": "X"', "[1]", '"X"', '{"record_id": {"a": 1}}', '{"record_id": true}',
     '{"result_value": NaN}', "[" * 5000],
)  # fmt: skip
def test_a_damaged_json_line_does_not_affect_its_neighbours(bad: str) -> None:
    rows = read(f'{{"record_id": "A"}}\n{bad}\n{{"record_id": "B"}}', SourceFormat.JSONL)
    assert [row.problem for row in rows] == [None, RowProblem.MALFORMED_ROW, None]
    assert rows[1].raw == bad


VALUES = '{"record_id": " A ", "result_value": 4.10, "reference_low": 7, "qc_status": null}'


@pytest.mark.parametrize(
    ("text", "source_format"), [(VALUES, SourceFormat.JSONL), (f"[{VALUES}]", SourceFormat.JSON)]
)
def test_json_values_become_the_text_a_csv_file_would_have(
    text: str, source_format: SourceFormat
) -> None:
    (row,) = read(text, source_format)
    assert row.raw == VALUES
    assert row.values == {
        "record_id": "A", "result_value": "4.1", "reference_low": "7", "qc_status": "",
    }  # fmt: skip


@pytest.mark.parametrize("indent", [None, 2])
def test_a_json_array_is_read_across_buffer_boundaries(indent: int | None) -> None:
    """About 600 kB, so records and multi-byte characters straddle many reads."""
    records = [{"record_id": f"R{n}", "unit": "µg/L é 漢" * (n % 7)} for n in range(6000)]
    text = json.dumps(records, indent=indent, ensure_ascii=False)
    rows = read(text, SourceFormat.JSON)
    assert [(r.line, r.values["record_id"]) for r in rows] == [
        (n + 1, f"R{n}") for n in range(6000)
    ]
    assert [json.loads(row.raw) for row in rows] == records


def test_a_json_array_element_that_is_not_a_record_is_returned_as_a_problem() -> None:
    rows = read('[{"record_id": "A"}, 12, {"record_id": "B"}]', SourceFormat.JSON)
    assert ids(rows) == [(1, "A", None), (2, None, RowProblem.MALFORMED_ROW), (3, "B", None)]
    assert rows[1].raw == "12"


def test_a_number_is_not_cut_in_two_at_the_end_of_a_buffer() -> None:
    """Numbers are never records, but misreading one would break the array after it."""
    numbers = [str(n) for n in range(10_000, 50_000)]
    rows = read(f"[{','.join(numbers)}]", SourceFormat.JSON)
    assert [row.raw for row in rows] == numbers


def test_an_empty_json_array_has_no_rows() -> None:
    assert read("\n [ ] \n", SourceFormat.JSON) == []


@pytest.mark.parametrize(
    ("text", "message"),
    [("", "expected a JSON array"), ('{"a": 1}', "expected a JSON array"),
     ('[{"a": 1}, {"a": ', "record 2 is not valid JSON"), ('[{"a": 1}', "broken after record 1"),
     ('[{"a": 1} {"a": 2}]', "broken after record 1"), ('[{"a": 1},]', "record 2 is not valid"),
     ("[{}] x", "more text after"), (b"[\xff]", "not valid UTF-8"),
     ('["' + "x" * 3 * MAX_ROW_BYTES + '"]', "record 1 is not valid JSON, or is too long")],
)  # fmt: skip
def test_a_broken_json_array_is_reported(text: str | bytes, message: str) -> None:
    with pytest.raises(SourceError, match=message):
        read(text, SourceFormat.JSON)


# Memory


class Endless(io.RawIOBase):
    """A file that is generated while it is read, so only the reader can use memory."""

    def __init__(self, start: bytes, row: bytes, rows: int) -> None:
        self._parts: Iterator[bytes] = iter([start, *[row] * rows])
        self._rest = b""

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: memoryview) -> int:  # type: ignore[override]
        while not self._rest:
            if (part := next(self._parts, None)) is None:
                return 0
            self._rest = part
        size = min(len(buffer), len(self._rest))
        buffer[:size], self._rest = self._rest[:size], self._rest[size:]
        return size


@pytest.mark.parametrize("source_format", list(SourceFormat))
def test_memory_does_not_grow_with_the_file(source_format: SourceFormat) -> None:
    record = json.dumps(dict.fromkeys(FIELDS, "some value"))
    start, row = {
        SourceFormat.CSV: (f"{HEADER}\n", f"{csv_line('A')}\n"),
        SourceFormat.JSONL: (f"{record}\n", f"{record}\n"),
        SourceFormat.JSON: (f"[{record}", f",{record}"),
    }[source_format]

    def peak(rows: int) -> int:
        file = io.BufferedReader(Endless(start.encode(), row.encode(), rows))
        reader = read_rows(file, source_format)
        tracemalloc.start()
        read = sum(1 for _, _ in zip(range(rows), reader, strict=False))
        size = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert read == rows
        return size

    assert peak(20_000) < peak(2_000) + 100_000  # The larger file has at least 1.5 MB more.
