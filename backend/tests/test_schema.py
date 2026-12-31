"""Every constraint is tested: a valid row is accepted, and one that breaks it is refused."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Connection, Engine, ForeignKeyConstraint, create_engine, insert, text
from sqlalchemy.exc import IntegrityError

from app.migrate import alembic_config
from app.models import Base

pytestmark = pytest.mark.integration

TABLES = Base.metadata.tables
T0 = datetime(2026, 3, 2, 8, 0, tzinfo=UTC)
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
Values = dict[str, Any]


@pytest.fixture(scope="module")
def engine(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Connection]:
    """A connection whose changes are undone after the test."""
    with engine.connect() as connection:
        yield connection
        connection.rollback()


@dataclass
class World:
    """Valid parent rows. The "other" ones belong to another laboratory or department."""

    ids: dict[str, int]

    def valid(self, table: str, n: int = 1) -> Values:
        """A valid row. Rows with different n do not collide on any unique constraint."""
        i = self.ids
        place = {"laboratory_id": i["laboratory"], "department_id": i["department"]}
        rows: dict[str, Values] = {
            "laboratories": {"code": f"LAB-{n}"},
            "departments": {"name": f"department {n}"},
            "instruments": {"code": f"INS-{n}", **place},
            "reagent_batches": {"code": f"RB-{n}", **place},
            "test_definitions": {
                "code": f"T{n}", "department_id": i["department"], "category": "Metabolic",
                "unit": "mg/dL", "reference_low": 70, "reference_high": 99,
            },
            "unit_conversions": {
                "test_definition_id": i["test_definition"], "unit": f"unit {n}", "factor": 18.0,
            },
            "ingestion_runs": {
                "source_name": "records.csv", "source_format": "csv", "source_sha256": "a" * 64,
            },
            "rejected_records": {
                "ingestion_run_id": i["ingestion_run"], "source_line": n + 1, "raw": "x,y",
                "reason": "missing_field", "errors": [{"code": "missing_field"}],
            },
            "samples": {
                "code": f"SMP-{n}", "laboratory_id": i["laboratory"], "collected_at": T0,
                "arrived_at": T0 + HOUR,
            },
            "test_results": {
                "source_record_id": f"REC-{n}", "ingestion_run_id": i["ingestion_run"],
                "sample_id": i["sample"], "test_definition_id": i["test_definition"], **place,
                "instrument_id": i["instrument"], "reagent_batch_id": i["reagent_batch"],
                "status": "completed", "qc_status": "pass", "instrument_status": "ok",
                "arrived_at": T0 + HOUR, "started_at": T0 + 2 * HOUR,
                "completed_at": T0 + 2 * HOUR + 8 * MINUTE, "value": 92.0,
            },
            "model_versions": {
                "purpose": "forecasting", "name": "seasonal_naive", "version": str(n),
                "trained_from": T0, "trained_to": T0 + HOUR,
            },
            "detected_anomalies": {
                "model_version_id": i["model_version"], "category": "workload",
                "severity": "high", **place, "instrument_id": None,
                "window_start": T0 + n * HOUR, "window_end": T0 + (n + 1) * HOUR,
                "detected_at": T0 + (n + 1) * HOUR, "score": 4.2, "observed": 90,
                "expected": 40, "evidence": {},
            },
            "forecast_runs": {
                "model_version_id": i["model_version"], "trained_from": date(2026, 1, 1),
                "trained_to": date(2026, 3, 2), "coverage": 0.9, "input_sha256": "0" * 64,
                "metrics": {},
            },
            "forecast_series": {
                "run_id": i["forecast_run"], "measure": "tests", **place,
                "instrument_id": i["instrument"], "test_category": str(n), "history_days": 61,
            },
            "workload_forecasts": {
                "series_id": i["forecast_series"],
                "target_date": date(2026, 3, 3) + timedelta(days=n), "predicted": 100,
                "lower": 80, "upper": 120,
            },
            "daily_tests": {
                "day": date(2026, 4, 1) + timedelta(days=n), **place, "instrument_id": None,
                "test_definition_id": i["test_definition"], "arrived": 3, "completed": 1,
                "failed": 0,
            },
            "instrument_days": {
                "day": date(2026, 4, 1) + timedelta(days=n), "instrument_id": i["instrument"],
                "busy_seconds": 60.5,
            },
        }  # fmt: skip
        return rows[table]


def add(db: Connection, table: str, values: Values) -> int | None:
    result = db.execute(insert(TABLES[table]).values(values))
    key = result.inserted_primary_key
    return int(key[0]) if key is not None and "id" in TABLES[table].c else None


@pytest.fixture
def world(db: Connection) -> World:
    world = World(dict.fromkeys(
        ("laboratory", "department", "test_definition", "ingestion_run", "instrument",
         "reagent_batch", "sample", "model_version", "forecast_run", "forecast_series"), 0,
    ))  # fmt: skip
    ids = world.ids
    singular = {
        "laboratories": "laboratory", "departments": "department",
        "instruments": "instrument", "reagent_batches": "reagent_batch",
        "test_definitions": "test_definition", "samples": "sample",
        "ingestion_runs": "ingestion_run", "model_versions": "model_version",
        "forecast_runs": "forecast_run", "forecast_series": "forecast_series",
    }  # fmt: skip
    for table, name in singular.items():
        ids[name] = add(db, table, world.valid(table, 101)) or 0
    for table in ("laboratories", "departments"):
        ids[f"other_{singular[table]}"] = add(db, table, world.valid(table, 102)) or 0
    for table in ("instruments", "reagent_batches", "test_definitions"):
        elsewhere = {"department_id": ids["other_department"]}
        ids[f"other_{singular[table]}"] = add(db, table, world.valid(table, 102) | elsewhere) or 0
    return world


@pytest.mark.parametrize("table", sorted(TABLES))
def test_valid_rows_are_accepted(db: Connection, world: World, table: str) -> None:
    add(db, table, world.valid(table, 1))
    add(db, table, world.valid(table, 2))


# Constraint name, table, and the change to a valid row that breaks it.
QUEUED: Values = {
    "status": "queued", "instrument_id": None, "reagent_batch_id": None, "started_at": None,
    "instrument_status": None, "completed_at": None, "value": None, "qc_status": None,
}  # fmt: skip
FINISHED: Values = {"started_at": T0, "finished_at": T0 + HOUR}

CHECKS: list[tuple[str, str, Values]] = [
    ("reference_range_ordered", "test_definitions", {"reference_low": 100}),
    ("reference_range_complete", "test_definitions", {"reference_low": None}),
    ("factor_positive", "unit_conversions", {"factor": 0}),
    ("factor_positive", "unit_conversions", {"factor": float("nan")}),
    ("source_format_known", "ingestion_runs", {"source_format": "xlsx"}),
    ("source_sha256_valid", "ingestion_runs", {"source_sha256": "A" * 64}),
    ("counts_not_negative", "ingestion_runs", {"accepted": 1, "rejected": -1}),
    ("effort_not_negative", "ingestion_runs", {"attempts": -1}),
    ("effort_not_negative", "ingestion_runs", {"active_seconds": -0.1}),
    ("counts_balance", "ingestion_runs", {"received": 10, "accepted": 8, "rejected": 1}),
    ("times_match_status", "ingestion_runs", {"status": "running"}),
    ("times_match_status", "ingestion_runs", {"status": "succeeded", "started_at": T0}),
    ("times_match_status", "ingestion_runs", {"status": "running", **FINISHED}),
    ("times_match_status", "ingestion_runs", {"status": "pending", **FINISHED}),
    ("times_ordered", "ingestion_runs",
     {"status": "succeeded", "started_at": T0, "finished_at": T0 - HOUR}),
    ("error_matches_status", "ingestion_runs", {"status": "failed", **FINISHED}),
    ("error_matches_status", "ingestion_runs", {"status": "succeeded", "error": "x", **FINISHED}),
    ("source_line_positive", "rejected_records", {"source_line": 0}),
    ("reason_is_a_code", "rejected_records", {"reason": "Missing field!"}),
    ("errors_listed", "rejected_records", {"errors": []}),
    ("errors_listed", "rejected_records", {"errors": {"code": "x"}}),
    ("times_ordered", "samples", {"arrived_at": T0 - MINUTE}),
    ("fields_match_status", "test_results", {"value": None}),
    ("fields_match_status", "test_results", {"qc_status": None}),
    ("fields_match_status", "test_results", {"instrument_id": None}),
    ("fields_match_status", "test_results", {"status": "failed"}),
    ("fields_match_status", "test_results", {"status": "in_progress"}),
    ("fields_match_status", "test_results", {"status": "queued"}),
    ("fields_match_status", "test_results", QUEUED | {"started_at": T0 + 2 * HOUR}),
    ("starts_after_arrival", "test_results", {"started_at": T0}),
    ("run_time_possible", "test_results", {"completed_at": T0 + HOUR}),
    ("run_time_possible", "test_results", {"completed_at": T0 + 27 * HOUR}),
    ("value_finite", "test_results", {"value": float("nan")}),
    ("value_finite", "test_results", {"value": float("-inf")}),
    ("purpose_known", "model_versions", {"purpose": "guessing"}),
    ("training_window_ordered", "model_versions", {"trained_to": T0}),
    ("training_window_ordered", "model_versions", {"trained_to": None}),
    ("category_known", "detected_anomalies", {"category": "bad luck"}),
    ("window_ordered", "detected_anomalies", {"window_start": T0 + 9 * HOUR}),
    ("detected_after_window", "detected_anomalies", {"detected_at": T0}),
    ("resolved_after_detection", "detected_anomalies", {"resolved_at": T0}),
    ("numbers_finite", "detected_anomalies", {"score": float("inf")}),
    ("interval_ordered", "workload_forecasts", {"lower": 101}),
    ("interval_ordered", "workload_forecasts", {"upper": 99}),
    ("interval_ordered", "workload_forecasts", {"lower": -1}),
    ("coverage_is_a_fraction", "forecast_runs", {"coverage": 90}),
    ("training_window_ordered", "forecast_runs", {"trained_to": date(2025, 12, 31)}),
    ("measure_known", "forecast_series", {"measure": "patients"}),
    ("instrument_has_a_place", "forecast_series", {"laboratory_id": None}),
    ("history_not_negative", "forecast_series", {"history_days": -1}),
    ("counts_not_negative", "daily_tests", {"completed": -1}),
    ("fits_into_a_day", "instrument_days", {"busy_seconds": 86_401}),
    ("fits_into_a_day", "instrument_days", {"busy_seconds": -1}),
]  # fmt: skip

# Two rows that share only these columns must collide.
UNIQUES: dict[str, tuple[str, tuple[str, ...]]] = {
    "uq_laboratories_code": ("laboratories", ("code",)),
    "uq_departments_name": ("departments", ("name",)),
    "uq_instruments_code": ("instruments", ("code",)),
    "uq_reagent_batches_code": ("reagent_batches", ("code",)),
    "uq_test_definitions_code": ("test_definitions", ("code",)),
    "pk_unit_conversions": ("unit_conversions", ("test_definition_id", "unit")),
    "uq_rejected_records_ingestion_run_id_source_line": (
        "rejected_records", ("ingestion_run_id", "source_line")),
    "uq_samples_code": ("samples", ("code",)),
    "uq_test_results_source_record_id": ("test_results", ("source_record_id",)),
    "uq_model_versions_purpose_name_version": ("model_versions", ("purpose", "name", "version")),
    # Null instruments and scopes must count as equal in the next two.
    "uq_detected_anomalies_finding": ("detected_anomalies", ("detected_at",)),
    "uq_forecast_series_scope": ("forecast_series", ("run_id", "measure", "test_category")),
    "pk_workload_forecasts": ("workload_forecasts", ("series_id", "target_date")),
    # Here too, tests that wait for an instrument belong together.
    "uq_daily_tests_place": ("daily_tests", ("day",)),
    "pk_instrument_days": ("instrument_days", ("day", "instrument_id")),
}  # fmt: skip

# Each part exists on its own, but they do not belong together.
MISMATCHES: list[tuple[str, str, Callable[[World], Values]]] = [
    ("fk_test_results_instrument", "test_results",
     lambda w: {"instrument_id": w.ids["other_instrument"]}),
    ("fk_test_results_reagent_batch", "test_results",
     lambda w: {"reagent_batch_id": w.ids["other_reagent_batch"]}),
    ("fk_test_results_test_definition", "test_results",
     lambda w: {"test_definition_id": w.ids["other_test_definition"]}),
    ("fk_test_results_sample", "test_results",
     lambda w: QUEUED | {"laboratory_id": w.ids["other_laboratory"]}),
    ("fk_test_results_sample", "test_results", lambda w: {"arrived_at": T0 + 61 * MINUTE}),
    ("fk_detected_anomalies_instrument", "detected_anomalies",
     lambda w: {"instrument_id": w.ids["other_instrument"]}),
    ("fk_forecast_series_instrument", "forecast_series",
     lambda w: {"instrument_id": w.ids["other_instrument"]}),
]  # fmt: skip


def broken_constraint(db: Connection, table: str, values: Values) -> str | None:
    with pytest.raises(IntegrityError) as error:
        add(db, table, values)
    name: str | None = error.value.orig.diag.constraint_name  # type: ignore[union-attr]
    return name


@pytest.mark.parametrize(("name", "table", "change"), CHECKS)
def test_check_constraints(
    db: Connection, world: World, name: str, table: str, change: Values
) -> None:
    assert broken_constraint(db, table, world.valid(table) | change) == f"ck_{table}_{name}"


@pytest.mark.parametrize("name", UNIQUES)
def test_unique_constraints(db: Connection, world: World, name: str) -> None:
    table, shared = UNIQUES[name]
    first, second = world.valid(table, 1), world.valid(table, 2)
    add(db, table, first)
    if table == "detected_anomalies":
        # The same moment, but based on a longer window.
        second |= {"window_start": first["window_start"] - HOUR, "window_end": first["window_end"]}
    if table == "forecast_series":
        for row in (first, second):  # the total of everything, where all columns are null
            row |= dict.fromkeys(("laboratory_id", "department_id", "instrument_id"))
        first |= {"test_category": None}
        add(db, table, first)
    assert broken_constraint(db, table, second | {c: first[c] for c in shared}) == name


@pytest.mark.parametrize(("name", "table", "change"), MISMATCHES)
def test_composite_foreign_keys_refuse_parts_that_do_not_belong_together(
    db: Connection, world: World, name: str, table: str, change: Callable[[World], Values]
) -> None:
    assert broken_constraint(db, table, world.valid(table) | change(world)) == name


def simple_foreign_keys() -> list[tuple[str, str, str]]:
    return sorted(
        (str(c.name), table.name, c.column_keys[0])
        for table in TABLES.values()
        for c in table.foreign_key_constraints
        if len(c.column_keys) == 1
    )


@pytest.mark.parametrize(("name", "table", "column"), simple_foreign_keys())
def test_simple_foreign_keys(
    db: Connection, world: World, name: str, table: str, column: str
) -> None:
    assert broken_constraint(db, table, world.valid(table) | {column: 32_000}) == name


@pytest.mark.parametrize("status", ["queued", "in_progress", "failed"])
def test_unfinished_results_may_leave_out_what_is_not_known(
    db: Connection, world: World, status: str
) -> None:
    empty = {
        "queued": list(QUEUED),
        "in_progress": ["completed_at", "value", "qc_status"],
        "failed": ["value", "qc_status"],
    }[status]
    row = world.valid("test_results") | dict.fromkeys(empty)
    add(db, "test_results", row | {"status": status})


def test_unusual_results_are_accepted(db: Connection, world: World) -> None:
    """Values far outside the reference range are findings, not errors."""
    for n, value in enumerate([0, -0.5, 4_000, 1e9]):
        add(db, "test_results", world.valid("test_results", n) | {"value": value})


def test_every_constraint_has_a_test(db: Connection) -> None:
    tested = {f"ck_{table}_{name}" for name, table, _ in CHECKS}
    tested |= set(UNIQUES) | {name for name, *_ in MISMATCHES}
    tested |= {name for name, *_ in simple_foreign_keys()}
    existing = set(
        db.scalars(
            text("""
            SELECT conname FROM pg_constraint
            WHERE connamespace = 'public'::regnamespace AND contype IN ('c', 'f', 'u', 'p')
              AND conrelid <> 'alembic_version'::regclass
            """)
        )
    )
    # Left out: generated single-column keys, and unique keys that cannot be violated
    # because they contain one. Those exist only as targets of composite foreign keys.
    generated = {f"pk_{name}" for name in TABLES} - set(UNIQUES)
    targets = {
        str(c.name)
        for table in TABLES.values()
        for c in table.constraints
        if c.name is not None and str(c.name).startswith(f"uq_{table.name}_id_")
    }
    assert existing - generated - targets == tested


def test_composite_targets_are_all_used() -> None:
    """A key that exists only to be referenced must be referenced."""
    referenced = {
        tuple(sorted(element.target_fullname for element in c.elements))
        for table in TABLES.values()
        for c in table.constraints
        if isinstance(c, ForeignKeyConstraint) and len(c.elements) > 1
    }
    assert referenced == {
        tuple(sorted(f"{name}.{column}" for column in columns))
        for name, columns in {
            "samples": ("id", "laboratory_id", "arrived_at"),
            "test_definitions": ("id", "department_id"),
            "instruments": ("id", "laboratory_id", "department_id"),
            "reagent_batches": ("id", "laboratory_id", "department_id"),
        }.items()
    }
