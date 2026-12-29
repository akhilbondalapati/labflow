"""Output of the statistical models."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BigId, CreatedAt, IntId, SmallRef
from app.models.ingestion import pg_enum


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Category(StrEnum):
    TURNAROUND_TIME = "turnaround_time"
    FAILURE_RATE = "failure_rate"
    WORKLOAD = "workload"
    PERFORMANCE_DEGRADATION = "performance_degradation"
    MEASUREMENT_SHIFT = "measurement_shift"
    QUEUE_LENGTH = "queue_length"
    REJECTION_RATE = "rejection_rate"
    INSTRUMENT_OUTAGE = "instrument_outage"


class ModelVersion(Base):
    """A method with fixed parameters, the data it was fitted on and how well it scored."""

    __tablename__ = "model_versions"
    __table_args__ = (
        UniqueConstraint("purpose", "name", "version"),
        CheckConstraint("purpose IN ('anomaly_detection', 'forecasting')", name="purpose_known"),
        CheckConstraint(
            "trained_from < trained_to AND num_nulls(trained_from, trained_to) <> 1",
            name="training_window_ordered",
        ),
    )

    id: Mapped[IntId]
    purpose: Mapped[str]
    name: Mapped[str]
    version: Mapped[str]
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    # Null for a method that is not trained once, but follows the most recent weeks.
    trained_from: Mapped[datetime | None]
    trained_to: Mapped[datetime | None]
    # The last time it was applied, and up to which moment of the data.
    last_run_at: Mapped[datetime | None]
    checked_until: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]


class DetectedAnomaly(Base):
    __tablename__ = "detected_anomalies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_detected_anomalies_instrument",
        ),
        # Running a detector again must not repeat its alerts. Two department-wide alerts
        # both have a null instrument, and count as equal here.
        UniqueConstraint(
            "model_version_id",
            "category",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "detected_at",
            name="uq_detected_anomalies_finding",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "category IN ('turnaround_time', 'failure_rate', 'workload',"
            " 'performance_degradation', 'measurement_shift', 'queue_length', 'rejection_rate',"
            " 'instrument_outage')",
            name="category_known",
        ),
        CheckConstraint("window_start < window_end", name="window_ordered"),
        # An alert cannot be raised before the data it is based on exists.
        CheckConstraint("detected_at >= window_end", name="detected_after_window"),
        CheckConstraint("resolved_at > detected_at", name="resolved_after_detection"),
        CheckConstraint(
            "least(score, observed, expected) > '-Infinity'"
            " AND greatest(score, observed, expected) < 'Infinity'",
            name="numbers_finite",
        ),
    )

    id: Mapped[BigId]
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    category: Mapped[str]
    severity: Mapped[Severity] = mapped_column(pg_enum(Severity, "severity"))
    laboratory_id: Mapped[int] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    instrument_id: Mapped[SmallRef | None]
    window_start: Mapped[datetime]
    window_end: Mapped[datetime]
    # In data time, so detection delay can be measured on historical data.
    detected_at: Mapped[datetime]
    # Null while the anomaly lasts, as far as the data shows.
    resolved_at: Mapped[datetime | None]
    score: Mapped[float]
    observed: Mapped[float]
    expected: Mapped[float]
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[CreatedAt]


class WorkloadForecast(Base):
    """Expected test volume for one day. A null scope column means "all of them"."""

    __tablename__ = "workload_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "generated_at",
            "model_version_id",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "test_category",
            "target_date",
            name="uq_workload_forecasts_target",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "0 <= lower AND lower <= predicted AND predicted <= upper AND upper < 'Infinity'",
            name="interval_ordered",
        ),
        CheckConstraint("coverage > 0 AND coverage < 1", name="coverage_is_a_fraction"),
    )

    id: Mapped[BigId]
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    generated_at: Mapped[datetime]
    target_date: Mapped[date]
    laboratory_id: Mapped[int | None] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instruments.id"))
    test_category: Mapped[str | None]
    predicted: Mapped[float]
    lower: Mapped[float]
    upper: Mapped[float]
    coverage: Mapped[float]  # intended share of actual values inside the interval
