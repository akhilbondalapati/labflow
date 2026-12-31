"""Time the API under load, on a year with about a million results.

Run with `make benchmark-api`. It uses its own database, labflow_api_benchmark, and its own API
server, started with the same command as the container. Clients send the next request as soon as
they have the answer to the last one, so `clients` requests are in progress all the time.
"""

import argparse
import hashlib
import http.client
import json
import os
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import create_engine, make_url, text

from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.store import run_detection
from app.core.config import Settings
from app.forecasting.config import ForecastConfig
from app.forecasting.store import run_forecast
from app.ingestion.catalog import read_catalog, store_catalog
from app.ingestion.pipeline import ingest, ingestion_engine
from app.migrate import MigrationSettings, migrate
from environment import database_container, forget, today
from environment import describe as environment_of
from evaluation_datasets import urls_of
from index_benchmark import measure
from ingestion_benchmark import eight_laboratories

DATABASE = "labflow_api_benchmark"
LABORATORIES = [f"LAB-{n:02}" for n in range(1, 9)]
DEPARTMENTS = ["hematology", "clinical chemistry", "immunology", "molecular diagnostics"]
FIRST_DAY, LAST_DAY = date(2026, 1, 1), date(2026, 12, 31)
MONTH, YEAR = 30, 365
TARGET_MS = 200

# What each page of a dashboard asks for. {period} is filled with dates, {place} with filters.
ANALYTICS: dict[str, tuple[str, dict[str, str]]] = {
    "overview": ("/analytics/overview", {}),
    "throughput by day": ("/analytics/throughput", {}),
    "throughput by day and department": ("/analytics/throughput", {"group_by": "department"}),
    "turnaround times": ("/analytics/turnaround-times", {}),
    "utilization": ("/analytics/utilization", {}),
    "data quality": ("/analytics/data-quality", {}),
}
OTHERS: dict[str, tuple[str, dict[str, str]]] = {
    "throughput by hour": ("/analytics/throughput", {"interval": "hour"}),
    "filters": ("/analytics/filters", {}),
    "anomalies": ("/anomalies", {}),
    "forecasts": ("/forecasts", {"group_by": "laboratory"}),
    "latest samples": ("/samples", {}),
    "samples of a day": ("/samples", {}),
}


@dataclass(frozen=True)
class Request:
    kind: str
    path: str


def requests(days: int, each: int, seed: int) -> list[Request]:
    """`each` requests of every kind, in random order. A third asks about everything, a third
    about one laboratory, and a third about one department of a laboratory. Months end on any day
    of the year, so that not every request finds the same rows in memory."""
    chance = random.Random(seed)  # noqa: S311 - not for security
    found = []
    # Hourly points are limited to 208 days, and the other lists have no period.
    kinds = ANALYTICS if days > MONTH else ANALYTICS | OTHERS
    for kind, (path, fixed) in kinds.items():
        for n in range(each):
            query = dict(fixed)
            if path.startswith("/analytics/") and kind != "filters":
                last = LAST_DAY - timedelta(days=chance.randint(0, YEAR - days))
                query["start_date"] = (last - timedelta(days=days - 1)).isoformat()
                query["end_date"] = last.isoformat()
                if n % 3:
                    query["laboratory"] = chance.choice(LABORATORIES)
                if n % 3 == 2:
                    query["department"] = chance.choice(DEPARTMENTS)
            if kind == "samples of a day":
                day = FIRST_DAY + timedelta(days=chance.randrange(YEAR))
                query |= {"start_date": day.isoformat(), "end_date": day.isoformat()}
            found.append(Request(kind, f"/api/v1{path}?{urlencode(query)}"))
        found.append(Request("no work (/health)", "/health"))
    chance.shuffle(found)
    return found


def prepare(source: Path) -> None:
    """Load the data through the real pipeline, then detect and forecast."""
    owner, api = urls_of(DATABASE)
    remove()
    admin = create_engine(make_url(owner).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    admin.dispose()
    migrate(MigrationSettings.model_validate(
        {"migration_database_url": owner, "database_url": api}))  # fmt: skip
    engine = ingestion_engine(Settings.model_validate({"database_url": api}))
    with tempfile.TemporaryDirectory() as folder, engine.begin() as connection:
        store_catalog(connection, read_catalog(eight_laboratories(Path(folder))))
    (run,) = ingest(engine, [source])
    assert run.error is None, run.error
    run_detection(engine, DetectionConfig())
    run_forecast(engine, ForecastConfig())
    engine.dispose()
    # Autovacuum does this within a minute or so. The measurements should not depend on when.
    settle = create_engine(owner, isolation_level="AUTOCOMMIT")
    with settle.connect() as connection:
        connection.execute(text("VACUUM ANALYZE"))
        connection.execute(text("CHECKPOINT"))
    settle.dispose()


def remove() -> None:
    owner = make_url(urls_of(DATABASE)[0]).set(database="postgres")
    admin = create_engine(owner, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
    admin.dispose()


@contextmanager
def api_server() -> Iterator[int]:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port: int = free.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "--factory", "app.main:create_app", "--port", str(port)],
        env={**os.environ, "LABFLOW_DATABASE_URL": urls_of(DATABASE)[1]},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        for _ in range(100):
            time.sleep(0.1)
            try:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                connection.request("GET", "/ready")
                if connection.getresponse().status == 200:
                    break
            except OSError:
                continue
        else:
            raise RuntimeError("the API did not start")
        yield port
    finally:
        server.terminate()
        server.wait(10)


@dataclass(frozen=True)
class Answer:
    request: Request
    ms: float
    status: int
    digest: str


def send(port: int, wanted: Sequence[Request], clients: int) -> tuple[list[Answer], float]:
    """All requests, each client taking the next one. Returns the answers and the seconds."""
    waiting = iter(wanted)
    lock = threading.Lock()
    answers: list[Answer] = []
    problems: list[BaseException] = []

    def client() -> None:
        try:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
            while True:
                with lock:
                    request = next(waiting, None)
                if request is None:
                    return
                began = time.perf_counter()
                connection.request("GET", request.path)
                response = connection.getresponse()
                body = response.read()
                ms = (time.perf_counter() - began) * 1000
                digest = hashlib.sha256(body).hexdigest()
                answers.append(Answer(request, ms, response.status, digest))
        except BaseException as error:
            problems.append(error)

    threads = [threading.Thread(target=client) for _ in range(clients)]
    began = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    seconds = time.perf_counter() - began
    if problems:
        raise problems[0]
    return answers, seconds


def percentiles(times: Sequence[float]) -> dict[str, float]:
    points = statistics.quantiles(times, n=100, method="inclusive")
    return {
        "p50_ms": round(points[49], 1),
        "p95_ms": round(points[94], 1),
        "p99_ms": round(points[98], 1),
        "max_ms": round(max(times), 1),
    }


def describe(rounds: Sequence[tuple[list[Answer], float]]) -> dict[str, Any]:
    kinds: dict[str, list[list[Answer]]] = defaultdict(list)
    for answers, _ in rounds:
        found = defaultdict(list)
        for answer in answers:
            found[answer.request.kind].append(answer)
        for kind, some in found.items():
            kinds[kind].append(some)
    result: dict[str, Any] = {}
    for kind, by_round in sorted(kinds.items()):
        everything = [a for some in by_round for a in some]
        result[kind] = {
            "requests": len(everything),
            "errors": sum(a.status != 200 for a in everything),
            **percentiles([a.ms for a in everything]),
            "p95_ms_by_round": [percentiles([a.ms for a in some])["p95_ms"] for some in by_round],
        }
    return {
        "requests_per_second": round(
            sum(len(answers) for answers, _ in rounds) / sum(seconds for _, seconds in rounds), 1
        ),
        "kinds": result,
    }


# The same question answered from all results and in the way the API does it.
ALTERNATIVES: dict[str, dict[str, str]] = {
    "tests per day": {
        "results": """
            SELECT date_trunc('day', completed_at), count(*) FILTER (WHERE status = 'completed')
            FROM test_results WHERE completed_at >= :since AND completed_at < :until GROUP BY 1""",
        "daily_tests": """
            SELECT day, sum(completed) FROM daily_tests
            WHERE day >= cast(:since AS date) AND day < cast(:until AS date) GROUP BY 1""",
    },
    "time in use per instrument": {
        "results": """
            SELECT instrument_id, (SELECT sum(upper(part) - lower(part)) FROM unnest(runs) AS part)
            FROM (SELECT instrument_id,
                         range_agg(tstzrange(greatest(started_at, :since),
                                             least(completed_at, :until))) AS runs
                  FROM test_results
                  WHERE completed_at > :since AND started_at < :until AND arrived_at < :until
                  GROUP BY 1) AS merged""",
        "instrument_days": """
            SELECT instrument_id, sum(busy_seconds) FROM instrument_days
            WHERE day >= cast(:since AS date) AND day < cast(:until AS date) GROUP BY 1""",
    },
    "turnaround times per department": {
        "sorted by PostgreSQL": """
            SELECT department_id, percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP
                       (ORDER BY extract(epoch FROM completed_at - arrived_at)::float8)
            FROM test_results
            WHERE completed_at >= :since AND completed_at < :until AND status = 'completed'
            GROUP BY 1""",
        "packed for NumPy": """
            SELECT department_id,
                   string_agg(float8send(date_part('epoch', completed_at - arrived_at)), '')
            FROM test_results
            WHERE completed_at >= :since AND completed_at < :until AND status = 'completed'
            GROUP BY 1""",
    },
}


def explain() -> dict[str, Any]:
    """Database time of the alternatives, one at a time, from EXPLAIN ANALYZE."""
    until = datetime(2027, 1, 1, tzinfo=UTC)
    engine = create_engine(urls_of(DATABASE)[1])
    with engine.connect() as connection:
        found = {
            f"{question}, {name}": {
                way: measure(
                    connection, sql, {"since": until - timedelta(days=days), "until": until}, 9
                )
                for way, sql in ways.items()
            }
            for question, ways in ALTERNATIVES.items()
            for name, days in (("month", MONTH), ("year", YEAR))
        }
    engine.dispose()
    return found


# Whether the files of the database are forgotten too, and not only PostgreSQL's own memory.
COLD = {"PostgreSQL's memory empty": False, "file cache empty too": True}


def compare_first_answers(port: int, container: str, rounds: int) -> dict[str, Any]:
    """The first answer with nothing in memory, and the second one to the same question."""
    owner = create_engine(urls_of(DATABASE)[0], isolation_level="AUTOCOMMIT")
    found: dict[str, dict[str, list[float]]] = {}
    with owner.connect() as connection:
        for _ in range(rounds):
            for days in (MONTH, YEAR):
                query = urlencode({
                    "start_date": (LAST_DAY - timedelta(days=days - 1)).isoformat(),
                    "end_date": LAST_DAY.isoformat(),
                })  # fmt: skip
                for kind, (path, fixed) in ANALYTICS.items():
                    extra = f"&{urlencode(fixed)}" if fixed else ""
                    request = Request(kind, f"/api/v1{path}?{query}{extra}")
                    name = f"{kind}, {'month' if days == MONTH else 'year'}"
                    for state, files in COLD.items():
                        forget(connection, container, files)
                        for when in (state, "again"):
                            ((answer,), _) = send(port, [request], 1)
                            assert answer.status == 200, answer
                            found.setdefault(name, {}).setdefault(when, []).append(answer.ms)
    owner.dispose()
    return {
        name: {
            when: {
                "median_ms": round(statistics.median(times), 1),
                "min_ms": round(min(times), 1),
                "max_ms": round(max(times), 1),
            }
            for when, times in states.items()
        }
        for name, states in found.items()
    }


SCENARIOS = {
    # The target of 200 ms is judged by the first one. The others show where the limits are.
    "month, 10 clients": (MONTH, 10, 60),
    "month, 1 client": (MONTH, 1, 20),
    "month, 30 clients": (MONTH, 30, 60),
    "year, 1 client": (YEAR, 1, 6),
    "year, 10 clients": (YEAR, 10, 12),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="records.csv with a million rows")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--keep", action="store_true", help="keep and reuse the database")
    args = parser.parse_args()

    owner = create_engine(urls_of(DATABASE)[0])
    if not (args.keep and exists()):
        prepare(args.source)
    with owner.connect() as connection:
        rows = connection.scalar(text("SELECT count(*) FROM test_results"))
        environment = environment_of(
            connection,
            "local. The API and its clients on the host, PostgreSQL in Docker",
            "one API process, image defaults, warm cache unless stated",
        )
    owner.dispose()
    alternatives = explain()
    for question, ways in alternatives.items():
        times = ", ".join(f"{way} {found['median_ms']} ms" for way, found in ways.items())
        print(f"{question}: {times}", flush=True)

    container = database_container()
    scenarios: dict[str, Any] = {}
    first_answers: dict[str, Any] = {}
    digests: dict[str, set[str]] = defaultdict(set)
    with api_server() as port:
        for name, (days, clients, each) in SCENARIOS.items():
            send(port, requests(days, min(each, 12), seed=0), clients)  # Warm up, not counted.
            rounds = []
            for number in range(1, args.rounds + 1):
                rounds.append(send(port, requests(days, each, seed=number), clients))
            for answers, _ in rounds:
                for answer in answers:
                    digests[answer.request.path].add(answer.digest)
            scenarios[name] = {"days": days, "clients": clients, **describe(rounds)}
            print(f"\n{name}: {scenarios[name]['requests_per_second']} requests/s")
            for kind, e in scenarios[name]["kinds"].items():
                print(
                    f"  {kind:34} P50 {e['p50_ms']:7.1f}  P95 {e['p95_ms']:7.1f}"
                    f"  P99 {e['p99_ms']:7.1f} ms  errors {e['errors']}"
                    f"  P95 by round {e['p95_ms_by_round']}",
                    flush=True,
                )

        if container:
            first_answers = compare_first_answers(port, container, rounds=5)
            for question, states in first_answers.items():
                times = ", ".join(f"{state} {e['median_ms']} ms" for state, e in states.items())
                print(f"{question}: {times}", flush=True)

    report = {
        "date": today(),
        "environment": environment,
        "test_results_rows": rows,
        # The same question must have the same answer, whoever asks at the same time.
        "questions_with_changing_answers": sum(len(found) > 1 for found in digests.values()),
        "target_p95_ms": TARGET_MS,
        "scenarios": scenarios,
        "first_answers": first_answers,
        "explain_analyze": alternatives,
    }  # fmt: skip
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nquestions with changing answers: {report['questions_with_changing_answers']}")
    if not args.keep:
        remove()


def exists() -> bool:
    owner = make_url(urls_of(DATABASE)[0]).set(database="postgres")
    engine = create_engine(owner)
    with engine.connect() as connection:
        found = connection.scalar(
            text("SELECT count(*) FROM pg_database WHERE datname = :name"), {"name": DATABASE}
        )
    engine.dispose()
    return bool(found)


if __name__ == "__main__":
    main()
