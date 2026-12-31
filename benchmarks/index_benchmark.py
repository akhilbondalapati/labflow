"""Time the named queries with and without candidate indexes, on about a million results.

Run with `make benchmark-indexes`. It uses its own database, labflow_benchmark, and replaces
it on every run.
"""

import argparse
import json
import os
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from sqlalchemy import Connection, create_engine, make_url, text

from app.migrate import alembic_config
from environment import describe, today
from named_queries import INDEXES, QUERIES

TIMES_BRIN = "test_results USING brin (arrived_at, completed_at) WITH (pages_per_range = 32)"

# Alternatives to compare for each query. The first one is a baseline without the index.
CANDIDATES: dict[str, dict[str, str]] = {
    "daily_workload": {
        "arrived": "test_results (arrived_at)",
        "lab_arrived": "test_results (laboratory_id, arrived_at)",
        "lab_arrived_covering": "test_results (laboratory_id, arrived_at) INCLUDE (department_id)",
        "times_brin": TIMES_BRIN,
    },
    "department_throughput": {
        "completed": "test_results (completed_at)",
        "lab_completed": "test_results (laboratory_id, completed_at)",
        "lab_department_completed": "test_results (laboratory_id, department_id, completed_at)",
        "times_brin": TIMES_BRIN,
    },
    "turnaround_distribution": {
        "completed": "test_results (completed_at)",
        "lab_completed": "test_results (laboratory_id, completed_at)",
        "lab_department_completed": "test_results (laboratory_id, department_id, completed_at)",
        "lab_completed_covering": "test_results (laboratory_id, completed_at)"
        " INCLUDE (department_id, arrived_at)",
        "times_brin": TIMES_BRIN,
    },
    "instrument_run_times": {
        "instrument_completed": "test_results (instrument_id, completed_at)",
        "times_brin": TIMES_BRIN,
    },
    "open_work": {
        "open_partial": "test_results (laboratory_id, department_id)"
        " WHERE status IN ('queued', 'in_progress')",
    },
    "sample_detail": {"sample": "test_results (sample_id)"},
    "rejections_by_day": {"occurred": "rejected_records (occurred_at)"},
    "yearly_workload": {
        "covering": "test_results (arrived_at) INCLUDE (laboratory_id, department_id)",
    },
}

# What the schema calls the candidates that it uses.
IN_THE_SCHEMA = {
    "ix_test_results_times": "times_brin",
    "ix_test_results_open": "open_partial",
    "ix_test_results_sample": "sample",
}


def chosen(query: str, candidates: dict[str, str]) -> str | None:
    """The candidate that the schema has for this query, if any."""
    return next(
        (IN_THE_SCHEMA[index] for index, queries in INDEXES.items()
         if query in queries and IN_THE_SCHEMA[index] in candidates),
        None,
    )  # fmt: skip


# The same question, answered from a fully normalized schema with arrival times only on samples.
JOINED_TURNAROUND = """
    SELECT r.department_id,
           percentile_cont(ARRAY[0.5, 0.95])
               WITHIN GROUP (ORDER BY extract(epoch FROM r.completed_at - s.arrived_at))
    FROM test_results r JOIN samples s ON s.id = r.sample_id
    WHERE r.laboratory_id = :laboratory AND r.completed_at >= :since AND r.completed_at < :until
    GROUP BY 1
"""

COLUMNS = (
    "record_id", "sample_id", "laboratory_id", "department", "instrument_id", "test_category",
    "test_type", "collected_at", "arrived_at", "started_at", "completed_at", "result_value",
    "unit", "reference_low", "reference_high", "processing_status", "qc_status",
    "instrument_status", "reagent_batch_id",
)  # fmt: skip

# The input has no damaged rows, so it needs no validation. This is not the ingestion pipeline.
LOAD = """
INSERT INTO laboratories (code) SELECT DISTINCT laboratory_id FROM raw ORDER BY 1;
INSERT INTO departments (name) SELECT DISTINCT department FROM raw ORDER BY 1;
INSERT INTO instruments (code, laboratory_id, department_id)
SELECT DISTINCT r.instrument_id, l.id, d.id FROM raw r
JOIN laboratories l ON l.code = r.laboratory_id JOIN departments d ON d.name = r.department
WHERE r.instrument_id IS NOT NULL ORDER BY 1;
INSERT INTO reagent_batches (code, laboratory_id, department_id)
SELECT DISTINCT r.reagent_batch_id, l.id, d.id FROM raw r
JOIN laboratories l ON l.code = r.laboratory_id JOIN departments d ON d.name = r.department
WHERE r.reagent_batch_id IS NOT NULL ORDER BY 1;
INSERT INTO test_definitions (code, department_id, category, unit, reference_low, reference_high)
SELECT DISTINCT r.test_type, d.id, r.test_category, r.unit, r.reference_low::float8,
       r.reference_high::float8
FROM raw r JOIN departments d ON d.name = r.department ORDER BY 1;
INSERT INTO ingestion_runs (source_name, source_format, source_sha256)
VALUES ('benchmark', 'csv', repeat('0', 64));
INSERT INTO samples (code, laboratory_id, collected_at, arrived_at)
SELECT DISTINCT r.sample_id, l.id, r.collected_at::timestamptz, r.arrived_at::timestamptz
FROM raw r JOIN laboratories l ON l.code = r.laboratory_id ORDER BY 4, 1;
INSERT INTO test_results (
    ingestion_run_id, sample_id, arrived_at, started_at, completed_at, value, reagent_batch_id,
    status, qc_status, instrument_status, laboratory_id, department_id, test_definition_id,
    instrument_id, source_record_id)
SELECT (SELECT max(id) FROM ingestion_runs), s.id, s.arrived_at, r.started_at::timestamptz,
       r.completed_at::timestamptz, r.result_value::float8, b.id,
       r.processing_status::processing_status, r.qc_status::qc_status,
       r.instrument_status::instrument_status, l.id, t.department_id, t.id, i.id, r.record_id
FROM raw r
JOIN laboratories l ON l.code = r.laboratory_id JOIN samples s ON s.code = r.sample_id
JOIN test_definitions t ON t.code = r.test_type
LEFT JOIN instruments i ON i.code = r.instrument_id
LEFT JOIN reagent_batches b ON b.code = r.reagent_batch_id
ORDER BY r.line;
-- As many rejected rows as the default simulation produces, about 2.3%.
INSERT INTO rejected_records (
    ingestion_run_id, source_line, reason, errors, raw, laboratory_id, department_id, occurred_at)
SELECT ingestion_run_id, id,
       (ARRAY['missing_field', 'invalid_timestamp', 'event_order', 'unknown_unit'])[1 + id % 4],
       '[{"code": "example"}]', repeat('x', 230), laboratory_id, department_id, completed_at
FROM test_results WHERE id % 43 = 0;
"""


def load(connection: Connection, source: Path) -> None:
    columns = ", ".join(f"{name} text" for name in COLUMNS)
    connection.execute(text(f"CREATE TEMP TABLE raw (line bigserial, {columns})"))
    driver = connection.connection.driver_connection
    assert driver is not None
    with (
        source.open("rb") as file,
        driver.cursor().copy(
            f"COPY raw ({', '.join(COLUMNS)}) FROM STDIN WITH (FORMAT csv, HEADER)"
        ) as copy,
    ):
        while chunk := file.read(1 << 20):
            copy.write(chunk)
    connection.execute(text("ANALYZE raw"))
    driver.cursor().execute(LOAD)  # Several statements, so SQLAlchemy cannot run them.
    connection.execute(text("DROP TABLE raw"))


def scan_types(plan: dict[str, Any]) -> list[str]:
    here = [plan["Node Type"]] if "Scan" in plan["Node Type"] else []
    return here + [name for child in plan.get("Plans", []) for name in scan_types(child)]


def measure(connection: Connection, sql: str, values: dict[str, Any], runs: int) -> dict[str, Any]:
    explain = text(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}")
    used = {name: value for name, value in values.items() if f":{name}" in sql}
    connection.execute(explain, used)  # Warm the cache, so that runs are comparable.
    plans = [connection.execute(explain, used).scalar_one()[0] for _ in range(runs)]
    times = [plan["Execution Time"] for plan in plans]
    return {
        "median_ms": round(statistics.median(times), 2),
        "min_ms": round(min(times), 2),
        "max_ms": round(max(times), 2),
        "buffers": plans[-1]["Plan"]["Shared Hit Blocks"] + plans[-1]["Plan"]["Shared Read Blocks"],
        "scans": sorted(set(scan_types(plans[-1]["Plan"]))),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="records.csv generated without faults")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=9)
    args = parser.parse_args()

    server = make_url(os.environ["LABFLOW_MIGRATION_DATABASE_URL"])
    admin = create_engine(server.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text("DROP DATABASE IF EXISTS labflow_benchmark WITH (FORCE)"))
        connection.execute(text("CREATE DATABASE labflow_benchmark"))
        environment = describe(
            connection,
            "local, PostgreSQL in Docker, warm cache",
            "one query at a time, image defaults",
        )

    engine = create_engine(server.set(database="labflow_benchmark"))
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0001")  # The schema without these indexes.
        load(connection, args.source)

    results: dict[str, Any] = {}
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("VACUUM ANALYZE"))
        rows = connection.scalar(text("SELECT count(*) FROM test_results"))
        latest = connection.scalar(text("SELECT max(arrived_at) FROM test_results"))
        assert isinstance(latest, datetime)
        instrument = connection.execute(
            text("SELECT id, laboratory_id, department_id FROM instruments ORDER BY id LIMIT 1")
        ).one()
        values = {
            "laboratory": instrument.laboratory_id,
            "department": instrument.department_id,
            "instrument": instrument.id,
            "sample": connection.scalar(text("SELECT max(id) / 2 FROM samples")),
            "since": latest - timedelta(days=60),
            "until": latest - timedelta(days=30),
        }
        sizes = {
            name: connection.scalar(text(f"SELECT pg_table_size('{name}') / 1048576.0"))
            for name in ("test_results", "samples", "rejected_records")
        }
        for query, candidates in CANDIDATES.items():
            sql = QUERIES[query]
            results[query] = {"none": measure(connection, sql, values, args.runs)}
            for name, definition in candidates.items():
                connection.execute(text(f"CREATE INDEX candidate ON {definition}"))
                connection.execute(text(f"VACUUM ANALYZE {definition.split()[0]}"))
                size = connection.scalar(text("SELECT pg_relation_size('candidate') / 1048576.0"))
                entry = measure(connection, sql, values, args.runs)
                results[query][name] = {
                    "index": definition,
                    "size_mb": round(float(size or 0), 2),
                    **entry,
                }
                if query == "turnaround_distribution" and name == "times_brin":
                    results["turnaround_joining_samples"] = {
                        name: measure(connection, JOINED_TURNAROUND, values, args.runs)
                    }
                connection.execute(text("DROP INDEX candidate"))

    report = {
        "date": today(),
        "environment": environment,
        "test_results_rows": rows,
        "table_mb": {name: round(float(size or 0), 1) for name, size in sizes.items()},
        "runs_per_measurement": args.runs,
        "in_the_schema": {
            query: used for query, found in CANDIDATES.items() if (used := chosen(query, found))
        },
        "queries": results,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    with admin.connect() as connection:
        connection.execute(text("DROP DATABASE labflow_benchmark WITH (FORCE)"))
    print(f"{rows:,} results, {report['table_mb']}")
    for query, entries in results.items():
        for name, e in entries.items():
            size = f"{e['size_mb']:.1f} MB" if "size_mb" in e else ""
            print(
                f"{query:24} {name:26} {e['median_ms']:9.2f} ms {size:>9}  {', '.join(e['scans'])}"
            )


if __name__ == "__main__":
    main()
