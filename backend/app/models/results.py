"""Samples and the tests run on them: the large tables."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BigId, BigRef, SmallRef
from app.models.ingestion import pg_enum


class ProcessingStatus(StrEnum):
    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class QcStatus(StrEnum):
    PASS = "pass"  # noqa: S105 - a quality control outcome, not a password
    WARNING = "warning"
    FAIL = "fail"


class InstrumentStatus(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


class Sample(Base):
    __tablename__ = "samples"
    __table_args__ = (
        UniqueConstraint("id", "laboratory_id", "arrived_at"),
        CheckConstraint("arrived_at >= collected_at", name="times_ordered"),
    )

    id: Mapped[BigId]
    code: Mapped[str] = mapped_column(unique=True)
    laboratory_id: Mapped[int] = mapped_column(ForeignKey("laboratories.id"))
    collected_at: Mapped[datetime]
    arrived_at: Mapped[datetime]


class TestResult(Base):
    """One test run on one sample.

    laboratory_id, department_id and arrived_at repeat facts held by the sample and the test
    definition, so that analytics can filter and measure turnaround without joins. Composite
    foreign keys make the copies safe: the database refuses a row where they disagree.
    """

    __tablename__ = "test_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ["sample_id", "laboratory_id", "arrived_at"],
            ["samples.id", "samples.laboratory_id", "samples.arrived_at"],
            name="fk_test_results_sample",
        ),
        ForeignKeyConstraint(
            ["test_definition_id", "department_id"],
            ["test_definitions.id", "test_definitions.department_id"],
            name="fk_test_results_test_definition",
        ),
        # Not checked while instrument_id or reagent_batch_id is null, as for a queued test.
        ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_test_results_instrument",
        ),
        ForeignKeyConstraint(
            ["reagent_batch_id", "laboratory_id", "department_id"],
            [
                "reagent_batches.id",
                "reagent_batches.laboratory_id",
                "reagent_batches.department_id",
            ],
            name="fk_test_results_reagent_batch",
        ),
        CheckConstraint(
            """CASE status
            WHEN 'queued' THEN num_nonnulls(instrument_id, reagent_batch_id, started_at,
                instrument_status, completed_at, value, qc_status) = 0
            WHEN 'in_progress' THEN num_nulls(instrument_id, reagent_batch_id, started_at,
                instrument_status) = 0 AND num_nonnulls(completed_at, value, qc_status) = 0
            WHEN 'failed' THEN num_nulls(instrument_id, reagent_batch_id, started_at,
                instrument_status, completed_at) = 0 AND num_nonnulls(value, qc_status) = 0
            WHEN 'completed' THEN num_nulls(instrument_id, reagent_batch_id, started_at,
                instrument_status, completed_at, value, qc_status) = 0
            ELSE false END""",
            name="fields_match_status",
        ),
        CheckConstraint("started_at >= arrived_at", name="starts_after_arrival"),
        CheckConstraint(
            "completed_at > started_at AND completed_at - started_at <= interval '1 day'",
            name="run_time_possible",
        ),
        # PostgreSQL sorts NaN above infinity, so this excludes NaN as well.
        CheckConstraint("value > '-Infinity' AND value < 'Infinity'", name="value_finite"),
        # Results arrive almost in time order, so neighbouring blocks cover a narrow period. A
        # BRIN index stores only each block range's limits. See docs/DATABASE.md for timings.
        Index(
            "ix_test_results_times",
            "arrived_at",
            "completed_at",
            postgresql_using="brin",
            postgresql_with={"pages_per_range": 32, "autosummarize": True},
        ),
        # Very few results are open at any moment, so this index stays tiny.
        Index(
            "ix_test_results_open",
            "laboratory_id",
            "department_id",
            postgresql_where=text("status IN ('queued', 'in_progress')"),
        ),
        Index("ix_test_results_sample", "sample_id"),
    )
    __test__ = False  # Not a pytest class, despite the name.

    # Ordered from wide to narrow, which avoids padding between columns in every row.
    id: Mapped[BigId]
    ingestion_run_id: Mapped[int] = mapped_column(ForeignKey("ingestion_runs.id"))
    sample_id: Mapped[BigRef]
    arrived_at: Mapped[datetime]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    value: Mapped[float | None]
    reagent_batch_id: Mapped[int | None]
    status: Mapped[ProcessingStatus] = mapped_column(pg_enum(ProcessingStatus, "processing_status"))
    qc_status: Mapped[QcStatus | None] = mapped_column(pg_enum(QcStatus, "qc_status"))
    instrument_status: Mapped[InstrumentStatus | None] = mapped_column(
        pg_enum(InstrumentStatus, "instrument_status")
    )
    laboratory_id: Mapped[SmallRef]
    department_id: Mapped[SmallRef]
    test_definition_id: Mapped[SmallRef]
    instrument_id: Mapped[SmallRef | None]
    # The source's identifier. Being unique, it makes repeated ingestion harmless.
    source_record_id: Mapped[str] = mapped_column(unique=True)
    # The unit the source used, only if the value was converted from it.
    converted_from: Mapped[str | None]
