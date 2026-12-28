"""Master data: the laboratories, their equipment and the tests they offer."""

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IntId, SmallId


class Laboratory(Base):
    __tablename__ = "laboratories"

    id: Mapped[SmallId]
    code: Mapped[str] = mapped_column(unique=True)


class Department(Base):
    """A field of work, such as hematology. Shared by all laboratories."""

    __tablename__ = "departments"

    id: Mapped[SmallId]
    name: Mapped[str] = mapped_column(unique=True)


class Instrument(Base):
    __tablename__ = "instruments"
    # The second key looks redundant because id is already unique. It is the target of the
    # composite foreign keys that tie a result to an instrument of its own department.
    __table_args__ = (UniqueConstraint("id", "laboratory_id", "department_id"),)

    id: Mapped[SmallId]
    code: Mapped[str] = mapped_column(unique=True)
    laboratory_id: Mapped[int] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))


class ReagentBatch(Base):
    __tablename__ = "reagent_batches"
    __table_args__ = (UniqueConstraint("id", "laboratory_id", "department_id"),)

    id: Mapped[IntId]
    code: Mapped[str] = mapped_column(unique=True)
    laboratory_id: Mapped[int] = mapped_column(ForeignKey("laboratories.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))


class TestDefinition(Base):
    __tablename__ = "test_definitions"
    __table_args__ = (
        UniqueConstraint("id", "department_id"),
        CheckConstraint("reference_low <= reference_high", name="reference_range_ordered"),
        CheckConstraint(
            "(reference_low IS NULL) = (reference_high IS NULL)", name="reference_range_complete"
        ),
    )
    __test__ = False  # Not a pytest class, despite the name.

    id: Mapped[SmallId]
    code: Mapped[str] = mapped_column(unique=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    category: Mapped[str]
    unit: Mapped[str]  # every stored result of this test uses this unit
    reference_low: Mapped[float | None]
    reference_high: Mapped[float | None]


class UnitConversion(Base):
    """Another unit in which a source may report a test. canonical = reported * factor."""

    __tablename__ = "unit_conversions"
    __table_args__ = (
        CheckConstraint("factor > 0 AND factor < 'Infinity'", name="factor_positive"),
    )

    test_definition_id: Mapped[int] = mapped_column(
        ForeignKey("test_definitions.id"), primary_key=True
    )
    unit: Mapped[str] = mapped_column(primary_key=True)
    factor: Mapped[float]
