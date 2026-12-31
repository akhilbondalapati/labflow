"""Where data came from, and what was refused."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, Enum, ForeignKey, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BigId, CreatedAt


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def pg_enum(enum: type[StrEnum], name: str) -> Enum:
    """A PostgreSQL enum that stores the lower-case values, not the Python member names."""
    return Enum(enum, name=name, values_callable=lambda e: [member.value for member in e])


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint("source_format IN ('csv', 'json', 'jsonl')", name="source_format_known"),
        CheckConstraint("source_sha256 ~ '^[0-9a-f]{64}$'", name="source_sha256_valid"),
        CheckConstraint(
            "least(received, accepted, rejected, duplicates, last_line) >= 0",
            name="counts_not_negative",
        ),
        CheckConstraint("least(attempts, active_seconds) >= 0", name="effort_not_negative"),
        # No row may vanish: each one received is accounted for exactly once.
        CheckConstraint("received = accepted + rejected + duplicates", name="counts_balance"),
        CheckConstraint(
            # A pending run may have started before: a failed one can be asked for again.
            "(status = 'pending' OR started_at IS NOT NULL)"
            " AND (status IN ('succeeded', 'failed')) = (finished_at IS NOT NULL)",
            name="times_match_status",
        ),
        CheckConstraint("finished_at >= started_at", name="times_ordered"),
        CheckConstraint("(status = 'failed') = (error IS NOT NULL)", name="error_matches_status"),
    )

    id: Mapped[BigId]
    source_name: Mapped[str]
    source_format: Mapped[str]
    source_sha256: Mapped[str]
    status: Mapped[RunStatus] = mapped_column(
        pg_enum(RunStatus, "run_status"), server_default=RunStatus.PENDING.value
    )
    created_at: Mapped[CreatedAt]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    received: Mapped[int] = mapped_column(server_default=text("0"))
    accepted: Mapped[int] = mapped_column(server_default=text("0"))
    rejected: Mapped[int] = mapped_column(server_default=text("0"))
    duplicates: Mapped[int] = mapped_column(server_default=text("0"))
    # Last source line that was committed. An interrupted run continues after it.
    last_line: Mapped[int] = mapped_column(server_default=text("0"))
    error: Mapped[str | None]
    # finished_at - started_at would include the time between two attempts.
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    active_seconds: Mapped[float] = mapped_column(server_default=text("0"))


class RejectedRecord(Base):
    """A source row that was refused, kept exactly as it was received."""

    __tablename__ = "rejected_records"
    __table_args__ = (
        # Also makes a resumed run safe, because a line cannot be quarantined twice.
        UniqueConstraint("ingestion_run_id", "source_line"),
        CheckConstraint("source_line > 0", name="source_line_positive"),
        CheckConstraint("reason ~ '^[a-z][a-z_]*$'", name="reason_is_a_code"),
        CheckConstraint(
            "jsonb_typeof(errors) = 'array' AND errors <> '[]'::jsonb", name="errors_listed"
        ),
    )

    id: Mapped[BigId]
    ingestion_run_id: Mapped[int] = mapped_column(ForeignKey("ingestion_runs.id"))
    source_line: Mapped[int]
    reason: Mapped[str]  # the first problem found, for grouping
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # every problem found
    raw: Mapped[str]
    # Read from the row when possible, so that rejection rates can be followed over time and
    # by place. A damaged row may not reveal them.
    laboratory_id: Mapped[int | None] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"))
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instruments.id"))
    occurred_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
