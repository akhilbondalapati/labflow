"""Known laboratories, instruments and tests: loading them, and looking them up.

Rows never add to the catalog. If they did, a mistyped instrument code would quietly become
a new instrument. Reagent batches are the exception, because new ones arrive all the time and
no list announces them. See docs/adr/0007-catalog-before-records.md.
"""

import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, Table, insert, select, update

from app.models import (
    Department,
    Instrument,
    Laboratory,
    TestDefinition,
    UnitConversion,
)

logger = logging.getLogger("labflow.ingestion")

DEFAULT_CATALOG = Path(__file__).with_name("catalog.toml")

Name = Annotated[str, Field(min_length=1, max_length=100)]
Factor = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Limit = Annotated[float, Field(allow_inf_nan=False)]


class CatalogError(Exception):
    """The catalog is missing, or would contradict results that are already stored."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)  # A mistyped key is an error.


class TestEntry(_Strict):
    __test__ = False  # Not a pytest class, despite the name.

    code: Name
    department: Name
    category: Name
    unit: Name
    reference_range: tuple[Limit, Limit] | None = None
    conversions: dict[Name, Factor] = {}

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.reference_range and self.reference_range[0] > self.reference_range[1]:
            raise ValueError(f"{self.code}: the reference range is reversed")
        if self.unit in self.conversions:
            raise ValueError(f"{self.code}: {self.unit} cannot be converted into itself")
        return self


class CatalogFile(_Strict):
    tests: list[TestEntry] = Field(min_length=1)
    # Laboratory code -> department name -> instrument codes
    laboratories: dict[Name, dict[Name, list[Name]]] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        departments = {test.department for test in self.tests}
        codes = [test.code for test in self.tests]
        instruments = []
        for laboratory, by_department in self.laboratories.items():
            if unknown := by_department.keys() - departments:
                raise ValueError(f"{laboratory}: no tests are defined for {sorted(unknown)}")
            instruments += [code for group in by_department.values() for code in group]
        for kind, values in (("test", codes), ("instrument", instruments)):
            if repeated := sorted({v for v in values if values.count(v) > 1}):
                raise ValueError(f"{kind} codes appear more than once: {repeated}")
        return self


def read_catalog(path: Path) -> CatalogFile:
    with path.open("rb") as file:
        return CatalogFile.model_validate(tomllib.load(file))


def _table(model: Any) -> Table:
    table = model.__table__
    assert isinstance(table, Table)  # noqa: S101 - narrows the type for mypy
    return table


def _save(
    connection: Connection,
    model: Any,
    key: str,
    rows: list[dict[str, Any]],
    fixed: tuple[str, ...] = (),
) -> dict[str, int]:
    """Add new rows and update changed ones. Return every row's id by its natural key.

    Columns in `fixed` give stored results their meaning, so changing one is refused.
    """
    table = _table(model)
    stored = {row[key]: row for row in connection.execute(select(table)).mappings()}
    ids = {name: int(row["id"]) for name, row in stored.items()}
    for row in rows:
        name = row[key]
        before = stored.get(name)
        if before is None:
            ids[name] = connection.scalars(insert(table).values(row).returning(table.c.id)).one()
        elif changed := [column for column in row if before[column] != row[column]]:
            if refused := sorted(set(changed) & set(fixed)):
                raise CatalogError(
                    f"{name}: {', '.join(refused)} cannot change, because stored results rely on it"
                )
            connection.execute(update(table).where(table.c.id == ids[name]).values(row))
    return ids


def store_catalog(connection: Connection, catalog: CatalogFile) -> None:
    """Add or update entries. Nothing is removed, because old results still refer to it."""
    departments = _save(
        connection,
        Department,
        "name",
        [{"name": name} for name in dict.fromkeys(test.department for test in catalog.tests)],
    )
    laboratories = _save(
        connection, Laboratory, "code", [{"code": code} for code in catalog.laboratories]
    )
    _save(
        connection,
        Instrument,
        "code",
        [
            {
                "code": code,
                "laboratory_id": laboratories[laboratory],
                "department_id": departments[department],
            }
            for laboratory, by_department in catalog.laboratories.items()
            for department, codes in by_department.items()
            for code in codes
        ],
        fixed=("laboratory_id", "department_id"),
    )
    tests = _save(
        connection,
        TestDefinition,
        "code",
        [
            {
                "code": test.code,
                "department_id": departments[test.department],
                "category": test.category,
                "unit": test.unit,
                "reference_low": test.reference_range[0] if test.reference_range else None,
                "reference_high": test.reference_range[1] if test.reference_range else None,
            }
            for test in catalog.tests
        ],
        fixed=("department_id", "unit"),
    )
    _store_conversions(connection, catalog, tests)


def _store_conversions(connection: Connection, catalog: CatalogFile, tests: dict[str, int]) -> None:
    table = _table(UnitConversion)
    stored = {(row.test_definition_id, row.unit): row.factor for row in
              connection.execute(select(table))}  # fmt: skip
    for test in catalog.tests:
        for unit, factor in test.conversions.items():
            before = stored.get((tests[test.code], unit))
            if before is None:
                values = {"test_definition_id": tests[test.code], "unit": unit, "factor": factor}
                connection.execute(insert(table).values(values))
            elif before != factor:
                raise CatalogError(
                    f"{test.code}: the factor for {unit} cannot change, because stored results"
                    " were converted with it"
                )


@dataclass(frozen=True, slots=True)
class Test:
    __test__ = False  # Not a pytest class, despite the name.

    id: int
    department_id: int
    factors: dict[str, float]  # by unit, including the test's own unit with factor 1
    unit: str


@dataclass(frozen=True, slots=True)
class Place:
    id: int
    laboratory_id: int
    department_id: int


@dataclass(frozen=True, slots=True)
class Catalog:
    """The catalog in memory, so that validating a row needs no query."""

    laboratories: dict[str, int]
    departments: dict[str, int]
    instruments: dict[str, Place]
    tests: dict[str, Test]


def load_catalog(connection: Connection) -> Catalog:
    laboratories = {r.code: r.id for r in connection.execute(select(_table(Laboratory)))}
    departments = {r.name: r.id for r in connection.execute(select(_table(Department)))}
    instruments = {
        r.code: Place(r.id, r.laboratory_id, r.department_id)
        for r in connection.execute(select(_table(Instrument)))
    }
    factors: dict[int, dict[str, float]] = {}
    for r in connection.execute(select(_table(UnitConversion))):
        factors.setdefault(r.test_definition_id, {})[r.unit] = r.factor
    tests = {
        r.code: Test(r.id, r.department_id, {r.unit: 1.0, **factors.get(r.id, {})}, r.unit)
        for r in connection.execute(select(_table(TestDefinition)))
    }
    if not (laboratories and tests):
        raise CatalogError("the catalog is empty. Run: python -m app.ingestion catalog")
    return Catalog(laboratories, departments, instruments, tests)
