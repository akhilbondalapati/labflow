"""Totals per day, so that questions about months and years do not read every result.

Triggers on test_results keep both tables up to date within the same transaction (migration
0007). Nothing else can write to them, so they cannot disagree with the results.
"""

from datetime import date

from sqlalchemy import CheckConstraint, Date, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, SmallRef


class DailyTests(Base):
    """Tests by UTC day: those that arrived on it, and those that ended on it."""

    __tablename__ = "daily_tests"
    __table_args__ = (
        UniqueConstraint(
            "day",
            "laboratory_id",
            "department_id",
            "test_definition_id",
            "instrument_id",
            name="uq_daily_tests_place",
            postgresql_nulls_not_distinct=True,
        ),
        # Falling below zero would mean that a result was not counted when it was stored.
        CheckConstraint("least(arrived, completed, failed) >= 0", name="counts_not_negative"),
    )

    day: Mapped[date] = mapped_column(Date)
    laboratory_id: Mapped[SmallRef]
    department_id: Mapped[SmallRef]
    test_definition_id: Mapped[SmallRef]
    instrument_id: Mapped[SmallRef | None]  # null while a test is waiting
    arrived: Mapped[int]
    completed: Mapped[int]
    failed: Mapped[int]

    # Only for SQLAlchemy, which needs a key. The database has the unique constraint.
    __mapper_args__ = {  # noqa: RUF012
        "primary_key": [
            "day", "laboratory_id", "department_id", "test_definition_id", "instrument_id",
        ]
    }  # fmt: skip


class InstrumentDay(Base):
    """How long an instrument had at least one test running on a UTC day."""

    __tablename__ = "instrument_days"
    __table_args__ = (CheckConstraint("busy_seconds BETWEEN 0 AND 86400", name="fits_into_a_day"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    instrument_id: Mapped[SmallRef] = mapped_column(primary_key=True)
    busy_seconds: Mapped[float]
