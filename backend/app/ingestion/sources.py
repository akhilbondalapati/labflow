"""Read source files row by row, in memory that does not grow with the file.

A damaged row never stops the file or hides its neighbours. It is returned with a problem, and
with its text, so that it can be quarantined.
"""

import codecs
import csv
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO

FIELDS = (
    "record_id", "sample_id", "laboratory_id", "department", "instrument_id", "test_category",
    "test_type", "collected_at", "arrived_at", "started_at", "completed_at", "result_value",
    "unit", "reference_low", "reference_high", "processing_status", "qc_status",
    "instrument_status", "reagent_batch_id",
)  # fmt: skip
# The catalog is the authority on these, so a source does not have to send them.
OPTIONAL_FIELDS = frozenset({"test_category", "reference_low", "reference_high"})

# A real row has about 250 bytes. Without a limit, a file with no line breaks would be read
# into memory as one row.
MAX_ROW_BYTES = 64 * 1024


class SourceError(Exception):
    """The file as a whole cannot be read, so no row in it can be trusted."""


class SourceFormat(StrEnum):
    CSV = "csv"
    JSONL = "jsonl"
    JSON = "json"


SUFFIXES = {
    ".csv": SourceFormat.CSV,
    ".jsonl": SourceFormat.JSONL,
    ".ndjson": SourceFormat.JSONL,
    ".json": SourceFormat.JSON,
}


class RowProblem(StrEnum):
    MALFORMED_ROW = "malformed_row"
    INVALID_ENCODING = "invalid_encoding"
    ROW_TOO_LONG = "row_too_long"


@dataclass(slots=True)
class SourceRow:
    line: int  # Line in the file, or the element's number in a JSON array.
    raw: str
    # Empty when the row is unreadable. A CSV row with too few columns keeps those it has, as
    # a hint about where it came from.
    values: dict[str, str] = field(default_factory=dict)
    problem: RowProblem | None = None


def detect_format(path: Path) -> SourceFormat:
    try:
        return SUFFIXES[path.suffix.lower()]
    except KeyError:
        raise SourceError(f"{path.name}: expected one of {', '.join(SUFFIXES)}") from None


def read_rows(file: BinaryIO, source_format: SourceFormat) -> Iterator[SourceRow]:
    match source_format:
        case SourceFormat.CSV:
            return _read_csv(file)
        case SourceFormat.JSONL:
            return _read_json_lines(file)
        case SourceFormat.JSON:
            return _read_json_array(file)


def _printable(data: bytes) -> str:
    """Text that PostgreSQL can store, whatever the bytes were."""
    return data.decode(errors="backslashreplace").replace("\x00", "\\x00")


def _lines(file: BinaryIO) -> Iterator[SourceRow]:
    """Split a file into lines. Blank lines hold no record and are passed over."""
    number = 0
    while data := file.readline(MAX_ROW_BYTES):
        number += 1
        if number == 1:
            data = data.removeprefix(b"\xef\xbb\xbf")  # Excel starts UTF-8 files with this.
        if len(data) == MAX_ROW_BYTES and not data.endswith(b"\n"):
            while (rest := file.readline(MAX_ROW_BYTES)) and not rest.endswith(b"\n"):
                pass
            yield SourceRow(number, _printable(data), problem=RowProblem.ROW_TOO_LONG)
            continue
        data = data.rstrip(b"\r\n")
        if not data.strip():
            continue
        try:
            yield SourceRow(number, data.decode())
        except UnicodeDecodeError:
            yield SourceRow(number, _printable(data), problem=RowProblem.INVALID_ENCODING)


def _read_csv(file: BinaryIO) -> Iterator[SourceRow]:
    """Each line is one row. A line break inside quotes is not supported, because a single
    stray quote would then swallow all the rows after it."""
    lines = _lines(file)
    header = next(lines, None)
    if header is None:
        raise SourceError("the file is empty")
    if header.problem:
        raise SourceError(f"the header cannot be read: {header.problem}")
    columns = [name.strip() for name in _split(header.raw) or []]
    if repeated := sorted({name for name in columns if columns.count(name) > 1}):
        # The names come from the file, and the message is stored and shown. So it must stay short.
        names = ", ".join(name[:40] for name in repeated[:5])
        raise SourceError(f"the header repeats columns: {names}")
    if missing := [f for f in FIELDS if f not in columns and f not in OPTIONAL_FIELDS]:
        raise SourceError(f"the header lacks columns: {', '.join(missing)}")

    for row in lines:
        if row.problem is None:
            values = _split(row.raw)
            if values is None or len(values) != len(columns):
                row.problem = RowProblem.MALFORMED_ROW
            row.values = {n: v.strip() for n, v in zip(columns, values or [], strict=False)}
        _finish(row)
        yield row


def _split(line: str) -> list[str] | None:
    try:
        return next(csv.reader([line], strict=True))
    except csv.Error:
        return None


def _read_json_lines(file: BinaryIO) -> Iterator[SourceRow]:
    for row in _lines(file):
        if row.problem is None:
            try:
                _fill(row, _DECODER.decode(row.raw))
            except (ValueError, RecursionError):
                row.problem = RowProblem.MALFORMED_ROW
        _finish(row)
        yield row


def _reject_constant(name: str) -> float:
    raise ValueError(f"{name} is not valid JSON")


_DECODER = json.JSONDecoder(parse_constant=_reject_constant)
_SPACE = re.compile(r"[ \t\r\n]*")


class _JsonText:
    """A window onto a JSON file that moves forward as elements are consumed."""

    def __init__(self, file: BinaryIO) -> None:
        self._file = file
        self._decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self._text = ""
        self._at = 0
        self._ended = False

    def _more(self) -> bool:
        chunk = self._file.read(MAX_ROW_BYTES)
        self._ended = not chunk
        try:
            added = self._decoder.decode(chunk, final=self._ended)
        except UnicodeDecodeError:
            raise SourceError("the file is not valid UTF-8") from None
        self._text, self._at = self._text[self._at :] + added, 0
        return not self._ended

    def peek(self) -> str:
        """The next character that is not white space, or "" at the end of the file."""
        while True:
            self._at = _SPACE.match(self._text, self._at).end()  # type: ignore[union-attr]
            if self._at < len(self._text):
                return self._text[self._at]
            if not self._more():
                return ""

    def take(self) -> str:
        character = self.peek()
        self._at += len(character)
        return character

    def element(self) -> tuple[object, str] | None:
        """The next value and its text, or None if it is broken or too long."""
        self.peek()
        while True:
            try:
                value, end = _DECODER.raw_decode(self._text, self._at)
            except (ValueError, RecursionError):
                pass
            else:
                # At the end of the window, "12" may be the start of "123".
                if end < len(self._text) or self._ended:
                    raw = self._text[self._at : end]
                    self._at = end
                    return value, raw
            if self._ended or len(self._text) - self._at > MAX_ROW_BYTES:
                return None
            self._more()


def _read_json_array(file: BinaryIO) -> Iterator[SourceRow]:
    """Read one array element at a time, instead of the whole array.

    Broken syntax ends the file here, unlike in the line-based formats: without line breaks,
    nothing shows where the next record starts.
    """
    text = _JsonText(file)
    if text.take() != "[":
        raise SourceError("expected a JSON array of records")
    number = 0
    separator = "," if text.peek() != "]" else text.take()
    while separator == ",":
        number += 1
        element = text.element()
        if element is None:
            raise SourceError(f"record {number} is not valid JSON, or is too long")
        value, raw = element
        row = SourceRow(number, raw)
        _fill(row, value)
        _finish(row)
        yield row
        separator = text.take()
    if separator != "]":
        raise SourceError(f"the JSON array is broken after record {number}")
    if text.peek():
        raise SourceError("there is more text after the JSON array")


def _fill(row: SourceRow, value: object) -> None:
    """Turn a JSON object into the text values that a CSV row would have."""
    if not isinstance(value, dict):
        row.problem = RowProblem.MALFORMED_ROW
        return
    for name, item in value.items():
        if item is None:
            row.values[name] = ""
        elif isinstance(item, str):
            row.values[name] = item.strip()
        elif isinstance(item, int | float) and not isinstance(item, bool):
            row.values[name] = str(item)
        else:
            row.problem = RowProblem.MALFORMED_ROW


def _finish(row: SourceRow) -> None:
    if "\x00" in row.raw:
        # Valid UTF-8, but PostgreSQL cannot store it.
        row.problem = RowProblem.INVALID_ENCODING
        row.raw = row.raw.replace("\x00", "\\x00")
