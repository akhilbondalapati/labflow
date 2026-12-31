"""Time complete ingestions: ways of writing, batch sizes, foreign keys and file sizes.

Run with `make benchmark-ingestion`. It uses its own database, labflow_benchmark, and replaces
it on every run. Each measurement reads, validates, compares and stores a file in a process of
its own, connected as the API's restricted role, exactly as `make ingest` does.
"""

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from itertools import islice
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Table, create_engine, insert, make_url, text

from app.core.config import Settings
from app.ingestion import loading
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import DEFAULT_BATCH_SIZE, ingest, ingestion_engine
from app.migrate import MigrationSettings, migrate
from environment import database_container, database_cpu_seconds, describe, today


def insert_singly(connection: Connection, target: Table, rows: Sequence[loading.Row]) -> None:
    """One statement and one network round trip per row."""
    for row in rows:
        connection.execute(insert(target), row)


def insert_batched(connection: Connection, target: Table, rows: Sequence[loading.Row]) -> None:
    """One prepared statement for all rows, sent without waiting for each answer."""
    if rows:
        connection.execute(insert(target), rows)


Writer = Callable[[Connection, Table, Sequence[loading.Row]], None]
WRITERS: dict[str, Writer] = {
    "single inserts": insert_singly,
    "batched inserts": insert_batched,
    "COPY": loading.copy_rows,
}

FOREIGN_KEYS = """
SELECT conname, pg_get_constraintdef(oid) AS definition FROM pg_constraint
WHERE conrelid = 'test_results'::regclass AND contype = 'f' AND cardinality(conkey) > 1
"""


def run_once(method: str, source: Path, batch_size: int) -> None:
    """One measurement, in a new process so that peak memory belongs to it alone."""
    loading.copy_rows = WRITERS[method]  # type: ignore[assignment]
    engine = ingestion_engine(Settings())
    cpu, began = time.process_time(), time.perf_counter()
    (run,) = ingest(engine, [source], batch_size)
    seconds, cpu = time.perf_counter() - began, time.process_time() - cpu
    engine.dispose()
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(
        json.dumps(
            {
                "seconds": seconds,
                "python_cpu_seconds": cpu,
                # macOS reports bytes, Linux kilobytes.
                "peak_memory_mb": peak / (1048576 if sys.platform == "darwin" else 1024),
                "counts": [run.received, run.accepted, run.rejected, run.duplicates],
            }
        )
    )


def eight_laboratories(folder: Path) -> Path:
    """The large dataset has eight laboratories with the same equipment. The catalog has three."""
    content = DEFAULT_CATALOG.read_text()
    first = content[content.index("[laboratories.LAB-01]") : content.index("[laboratories.LAB-02]")]
    path = folder / "catalog.toml"
    path.write_text(
        "\n".join([content, *(first.replace("LAB-01", f"LAB-0{n}") for n in range(4, 9))])
    )
    return path


def summary(runs: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Several runs of the same thing: the middle one, and how far the others are from it."""
    records = runs[0]["records"]
    seconds = [run["seconds"] for run in runs]
    entry = {
        "records": records,
        "seconds": [round(s, 2) for s in seconds],
        "median_seconds": round(statistics.median(seconds), 2),
        "median_records_per_second": round(records / statistics.median(seconds)),
        "slowest_records_per_second": round(records / max(seconds)),
        "fastest_records_per_second": round(records / min(seconds)),
        "python_cpu_seconds": round(
            statistics.median(run["python_cpu_seconds"] for run in runs), 2
        ),
        "peak_memory_mb": round(max(run["peak_memory_mb"] for run in runs)),
        "database_mb": runs[-1]["database_mb"],
    }
    database = [run["database_cpu_seconds"] for run in runs]
    if None not in database:
        entry["database_cpu_seconds"] = round(statistics.median(database), 2)
    return entry


STORED = ("test_results", "samples", "rejected_records", "daily_tests", "instrument_days")


def sizes(connection: Connection) -> dict[str, float]:
    """Megabytes of the tables that grow with every file, each with its indexes."""
    size = "SELECT pg_total_relation_size('{}') / 1048576.0"
    return {
        table: round(float(connection.scalar(text(size.format(table))) or 0), 1) for table in STORED
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="records.csv with a million rows")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    server = make_url(os.environ["LABFLOW_MIGRATION_DATABASE_URL"])
    owner_url = server.set(database="labflow_benchmark")
    api_url = make_url(os.environ["LABFLOW_DATABASE_URL"]).set(database="labflow_benchmark")
    admin = create_engine(server.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text("DROP DATABASE IF EXISTS labflow_benchmark WITH (FORCE)"))
        connection.execute(text("CREATE DATABASE labflow_benchmark"))
        environment = describe(
            connection,
            "local, PostgreSQL in Docker, one ingestion and no other load",
            f"{DEFAULT_BATCH_SIZE} rows per batch unless stated, image defaults",
        )
    container = database_container()
    urls = [url.render_as_string(hide_password=False) for url in (owner_url, api_url)]
    migrate(MigrationSettings.model_validate(
        {"migration_database_url": urls[0], "database_url": urls[1]}))  # fmt: skip
    variables = {**os.environ, "LABFLOW_DATABASE_URL": urls[1]}

    owner = create_engine(owner_url, isolation_level="AUTOCOMMIT")
    measured: dict[str, list[dict[str, Any]]] = {}
    counts: dict[int, list[int]] = {}
    with tempfile.TemporaryDirectory() as name, owner.connect() as connection:
        folder = Path(name)
        with connection.begin():
            store_catalog(connection, read_catalog(eight_laboratories(folder)))

        def measure(
            label: str,
            rows: int | None,
            method: str = "COPY",
            batch_size: int = DEFAULT_BATCH_SIZE,
            foreign_keys: bool = True,
        ) -> None:
            source = args.source
            if rows is not None:
                source = folder / f"{rows}.csv"
                if not source.exists():
                    with args.source.open() as full, source.open("w") as part:
                        part.writelines(islice(full, rows + 1))  # and the header
            connection.execute(
                text("TRUNCATE test_results, samples, reagent_batches, rejected_records,"
                     " ingestion_runs, daily_tests, instrument_days")
            )  # fmt: skip
            removed = [] if foreign_keys else connection.execute(text(FOREIGN_KEYS)).all()
            for key in removed:
                connection.execute(text(f"ALTER TABLE test_results DROP CONSTRAINT {key.conname}"))
            # Otherwise the disk may still be busy with the run before.
            connection.execute(text("CHECKPOINT"))
            command = [sys.executable, __file__, "--once", method, str(source), str(batch_size)]
            before = database_cpu_seconds(container)
            result = json.loads(subprocess.check_output(command, env=variables, text=True))
            after = database_cpu_seconds(container)
            result["database_cpu_seconds"] = (
                None if before is None or after is None else after - before
            )
            result["database_mb"] = sizes(connection)
            # Every method and setting has to do the same work.
            found = result.pop("counts")
            assert counts.setdefault(found[0], found) == found
            measured.setdefault(label, []).append({"records": found[0], **result})
            print(f"{label:32} {result['seconds']:7.2f} s", flush=True)
            if removed:
                connection.execute(text("TRUNCATE test_results"))
            for key in removed:
                connection.execute(
                    text(f"ALTER TABLE test_results ADD CONSTRAINT {key.conname} {key.definition}")
                )

        # Alternating, so that a slow moment on this computer cannot single out one variant.
        for _ in range(args.rounds):
            for method in WRITERS:
                measure(f"method: {method}", 20_000, method)
            for batch_size in (500, 2_000, 5_000, 20_000):
                measure(f"batch size: {batch_size}", 100_000, batch_size=batch_size)
            measure("foreign keys: without", 100_000, foreign_keys=False)
            for rows in (10_000, 100_000, 500_000, None):
                measure(f"records: {rows or 'all'}", rows)
    owner.dispose()
    with admin.connect() as connection:
        connection.execute(text("DROP DATABASE labflow_benchmark WITH (FORCE)"))
    admin.dispose()

    results = {label: summary(runs) for label, runs in measured.items()}
    report = {
        "date": today(),
        "environment": environment,
        "default_batch_size": DEFAULT_BATCH_SIZE,
        "counts_received_accepted_rejected_duplicates": list(counts.values()),
        "results": results,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    for label, entry in results.items():
        print(
            f"{label:32} {entry['records']:>9,} {entry['median_seconds']:8.2f} s"
            f" {entry['median_records_per_second']:>8,}/s {entry['peak_memory_mb']:>5} MB"
        )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--once"]:
        run_once(sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]))
    else:
        main()
