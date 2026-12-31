"""What the detectors may look at, as arrays, and what of it was known at any moment.

Times are hours since midnight (UTC) before the first arrival. The rule for all detectors: an
arrival is known when it happens, a start when it happens, and everything about how a test went
(duration, failure, value, quality control) only when it ends.
"""

import math
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import Connection, Float, Select, Text, cast, func, select

from app.analytics import deciding_runs
from app.models import Department, Instrument, Laboratory, RejectedRecord, TestDefinition
from app.models import TestResult as Result
from app.models.results import ProcessingStatus, QcStatus

Floats = NDArray[np.float64]
Ints = NDArray[np.int64]
Bools = NDArray[np.bool_]
NONE = -1
HOUR = 3_600
DAY = 24 * HOUR
STRIDE = 100_000  # more than the largest smallint


@dataclass(frozen=True)
class Place:
    """A department of one laboratory, or one of its instruments."""

    laboratory_id: int
    department_id: int
    laboratory: str
    department: str
    instrument_id: int | None = None
    instrument: str | None = None

    @property
    def name(self) -> str:
        return self.instrument or f"{self.laboratory} {self.department}"


@dataclass(frozen=True)
class Observations:
    """One entry per test. A time that is not known (yet) is NaN."""

    origin: datetime  # hour 0
    hours: int  # the detectors look at every full hour from 0 to this one
    departments: tuple[Place, ...]
    instruments: tuple[Place, ...]
    parent: Ints  # the department of each instrument, as an index
    tests: tuple[str, ...]

    sample: Ints
    department: Ints  # index into departments
    instrument: Ints  # index into instruments, or NONE
    test: Ints  # index into tests
    arrived: Floats
    started: Floats
    ended: Floats
    failed: Bools
    flagged: Bools  # quality control gave a warning or failed
    value: Floats

    # Rejected rows that name a department and a time. Their time is that of the arrival.
    rejected_department: Ints
    rejected: Floats

    def at(self, hour: float) -> datetime:
        return self.origin + timedelta(hours=float(hour))

    def first_seen(self, place: Place) -> float:
        """When a place started to work. Infinity if it never did."""
        if place.instrument_id is None:
            times = self.arrived[self.department == self.departments.index(place)]
        else:
            times = self.started[self.instrument == self.instruments.index(place)]
        return float(times.min()) if len(times) else math.inf

    def known_at(self, hour: int) -> "Observations":
        """The same data as it was at an earlier hour. Used to prove that nothing looks ahead."""
        here = self.arrived <= hour
        started = np.where(self.started <= hour, self.started, np.nan)
        ended = self.ended <= hour
        rejected = self.rejected <= hour
        return replace(
            self,
            hours=hour,
            sample=self.sample[here],
            department=self.department[here],
            instrument=np.where(np.isnan(started), NONE, self.instrument)[here],
            test=self.test[here],
            arrived=self.arrived[here],
            started=started[here],
            ended=np.where(ended, self.ended, np.nan)[here],
            failed=(self.failed & ended)[here],
            flagged=(self.flagged & ended)[here],
            value=np.where(ended, self.value, np.nan)[here],
            rejected_department=self.rejected_department[rejected],
            rejected=self.rejected[rejected],
        )


def _epoch(moment: Any) -> Any:
    """Seconds since 1970, or NaN for a missing time."""
    return func.coalesce(func.extract("epoch", moment).cast(Float), cast("NaN", Float))


def _columns(connection: Connection, query: Select[*tuple[Any, ...]]) -> list[NDArray[Any]]:
    rows = connection.execute(query).all()
    return [np.array([row[i] for row in rows]) for i in range(len(query.selected_columns))]


def _index_of(ids: NDArray[Any], known: list[int]) -> Ints:
    """Where each id is in a sorted list. An id that is not in it becomes NONE."""
    if not known:
        return np.full(len(ids), NONE)
    position = np.searchsorted(known, ids).clip(max=len(known) - 1)
    return np.where(np.array(known)[position] == ids, position, NONE)


def load(connection: Connection) -> Observations | None:
    """Read everything that was ingested, or return None if there is nothing."""
    sample, department, laboratory, instrument, test, arrived, started, ended, status, qc, value = (
        _columns(
            connection,
            select(
                Result.sample_id,
                Result.department_id,
                Result.laboratory_id,
                func.coalesce(Result.instrument_id, NONE),
                Result.test_definition_id,
                _epoch(Result.arrived_at),
                _epoch(Result.started_at),
                _epoch(Result.completed_at),
                cast(Result.status, Text),
                func.coalesce(cast(Result.qc_status, Text), ""),
                func.coalesce(Result.value, cast("NaN", Float)),
            ).order_by(Result.id),
        )
    )
    if len(sample) == 0:
        return None
    first = math.floor(arrived.min() / DAY) * DAY
    last = max(np.nanmax(times) for times in (arrived, started, ended) if not np.isnan(times).all())

    # Departments are identified by a single number: laboratory * STRIDE + department.
    places = connection.execute(
        select(
            Instrument.id,
            Instrument.code,
            Instrument.laboratory_id,
            Instrument.department_id,
            Laboratory.code.label("laboratory"),
            Department.name.label("department"),
        )
        .join(Laboratory, Laboratory.id == Instrument.laboratory_id)
        .join(Department, Department.id == Instrument.department_id)
        .order_by(Instrument.id)
    ).all()
    departments = {
        p.laboratory_id * STRIDE + p.department_id: Place(
            p.laboratory_id, p.department_id, p.laboratory, p.department
        )
        for p in places
    }
    keys = sorted(departments)
    instruments = [
        Place(p.laboratory_id, p.department_id, p.laboratory, p.department, p.id, p.code)
        for p in places
    ]
    parent = [keys.index(p.laboratory_id * STRIDE + p.department_id) for p in places]
    tests = connection.execute(
        select(TestDefinition.id, TestDefinition.code).order_by(TestDefinition.id)
    ).all()

    # Whoever corrects some rows sends the others again with them. Those did not go wrong twice, so
    # a row counts only in the first file that had it.
    first_run = func.min(RejectedRecord.ingestion_run_id).over(
        partition_by=func.md5(RejectedRecord.raw)
    )
    bad = (
        select(
            RejectedRecord.id,
            RejectedRecord.laboratory_id,
            RejectedRecord.department_id,
            _epoch(RejectedRecord.occurred_at).label("occurred"),
            (RejectedRecord.ingestion_run_id == first_run).label("first"),
        )
        .where(
            RejectedRecord.ingestion_run_id.in_(deciding_runs()),
            RejectedRecord.laboratory_id.is_not(None),
            RejectedRecord.department_id.is_not(None),
            RejectedRecord.occurred_at.is_not(None),
        )
        .subquery()
    )
    rejected_laboratory, rejected_department, rejected = _columns(
        connection,
        select(bad.c.laboratory_id, bad.c.department_id, bad.c.occurred)
        .where(bad.c.first)
        .order_by(bad.c.id),
    )
    observations = Observations(
        origin=datetime.fromtimestamp(first, UTC),
        hours=math.floor((last - first) / HOUR),
        departments=tuple(departments[key] for key in keys),
        instruments=tuple(instruments),
        parent=np.array(parent, dtype=np.int64),
        tests=tuple(t.code for t in tests),
        sample=sample,
        department=_index_of(laboratory * STRIDE + department, keys),
        instrument=_index_of(instrument, [p.id for p in places]),
        test=_index_of(test, [t.id for t in tests]),
        arrived=(arrived - first) / HOUR,
        started=(started - first) / HOUR,
        ended=(ended - first) / HOUR,
        failed=status == ProcessingStatus.FAILED.value,
        flagged=np.isin(qc, [QcStatus.WARNING.value, QcStatus.FAIL.value]),
        value=value,
        rejected_department=_index_of(rejected_laboratory * STRIDE + rejected_department, keys),
        rejected=(rejected - first) / HOUR,
    )
    # The last hour is not complete yet, so it is left for the next time.
    return observations.known_at(observations.hours)
