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


class Measure(StrEnum):
    """What a workload forecast counts."""

    TESTS = "tests"
    SAMPLES = "samples"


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
    # Observed, expected and score by the hour, around the alert, as the detector saw them. Null
    # for alerts from before this was stored, until the next detection.
    series: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[CreatedAt]


class ForecastRun(Base):
    """One application of a forecasting method to all the data known at that time."""

    __tablename__ = "forecast_runs"
    __table_args__ = (
        CheckConstraint("trained_from <= trained_to", name="training_window_ordered"),
        CheckConstraint("coverage > 0 AND coverage < 1", name="coverage_is_a_fraction"),
    )

    id: Mapped[IntId]
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    generated_at: Mapped[CreatedAt]
    # The first and last day of data, both included. The forecast starts one day later.
    trained_from: Mapped[date]
    trained_to: Mapped[date]
    coverage: Mapped[float]  # intended share of actual values inside the intervals
    # Of the daily counts, to see whether anything changed since.
    input_sha256: Mapped[str]
    # Accuracy on past days, by measure and level.
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ForecastSeries(Base):
    """What a run looked at. A null scope column means "all of them".

    A series with too little history is stored as well, without forecasts, so that its absence can
    be explained.
    """

    __tablename__ = "forecast_series"
    __table_args__ = (
        ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_forecast_series_instrument",
        ),
        UniqueConstraint(
            "run_id",
            "measure",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "test_category",
            name="uq_forecast_series_scope",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("measure IN ('tests', 'samples')", name="measure_known"),
        # The foreign key above is not checked if one of its columns is null.
        CheckConstraint(
            "instrument_id IS NULL OR num_nulls(laboratory_id, department_id) = 0",
            name="instrument_has_a_place",
        ),
        CheckConstraint("history_days >= 0", name="history_not_negative"),
    )

    id: Mapped[BigId]
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id"))
    measure: Mapped[str]
    laboratory_id: Mapped[int | None] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    instrument_id: Mapped[SmallRef | None]
    test_category: Mapped[str | None]
    history_days: Mapped[int]
    # Accuracy on past days. Null if there were too few to measure it.
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class WorkloadForecast(Base):
    """The forecast for one day. For days up to the run's trained_to, it is what the method
    would have said one to seven days earlier, for comparison with what happened."""

    __tablename__ = "workload_forecasts"
    __table_args__ = (
        CheckConstraint(
            "0 <= lower AND lower <= predicted AND predicted <= upper AND upper < 'Infinity'",
            name="interval_ordered",
        ),
    )

    series_id: Mapped[int] = mapped_column(ForeignKey("forecast_series.id"), primary_key=True)
    target_date: Mapped[date] = mapped_column(primary_key=True)
    predicted: Mapped[float]
    lower: Mapped[float]
    upper: Mapped[float]
