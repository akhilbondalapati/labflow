"""The figures of the performance page: saved results, stored rows and response times."""

import json
import logging
import shutil
import time
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.benchmarks import read_benchmarks
from app.core.response_times import KEPT, RecentRequests
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from app.main import create_app
from tests.conftest import IngestionDatabase, make_settings
from tests.test_ingestion import write
from tests.test_validation import row

RESULTS = Path(__file__).parents[2] / "benchmarks" / "results"
P = "/api/v1/performance"


def raw(name: str) -> Any:
    return json.loads((RESULTS / name).read_text())


# Saved results


def test_the_results_in_the_repository_can_all_be_read() -> None:
    found = read_benchmarks(RESULTS)
    assert found.ingestion
    assert found.api
    assert found.indexes
    assert found.detection
    assert found.forecasts
    assert len(found.goals) == 5


def test_every_goal_repeats_the_saved_number_and_judges_it() -> None:
    goals = {goal.name: goal for goal in read_benchmarks(RESULTS).goals}
    largest = raw("ingestion_benchmark.json")["results"]["records: all"]
    assert goals["records_ingested"].measured == largest["records"]
    # The median, not the fastest run.
    assert goals["ingestion_speed"].measured == largest["median_records_per_second"]
    kinds = raw("api_benchmark.json")["scenarios"]["month, 10 clients"]["kinds"]
    assert goals["response_time"].measured == max(kind["p95_ms"] for kind in kinds.values())
    shipped = raw("anomaly_evaluation.json")["methods"]["as_shipped"]["at_least_10_records"]
    assert goals["anomaly_f1"].measured == shipped["f1"]
    methods = raw("forecast_evaluation.json")["scenarios"]["as_simulated"]["methods"]
    assert goals["forecast_mape"].measured == methods["weekday_smoothing"]["target_mape"]
    for goal in goals.values():
        better = (
            goal.measured >= goal.target if goal.more_is_better else goal.measured < goal.target
        )
        assert goal.met == better


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A copy of the results that a test may change."""
    return Path(shutil.copytree(RESULTS, tmp_path / "results"))


def change(path: Path, value: Any, *keys: str) -> None:
    content = json.loads(path.read_text())
    inner = content
    for key in keys[:-1]:
        inner = inner[key]
    inner[keys[-1]] = value
    path.write_text(json.dumps(content))


@pytest.mark.parametrize(("p95", "met"), [(199.9, True), (200.0, False), (1_000.0, False)])
def test_the_slowest_endpoint_decides_about_the_response_time(
    folder: Path, p95: float, met: bool
) -> None:
    kinds = ("scenarios", "month, 10 clients", "kinds", "filters", "p95_ms")
    change(folder / "api_benchmark.json", p95, *kinds)
    found = read_benchmarks(folder)
    (goal,) = [goal for goal in found.goals if goal.name == "response_time"]
    assert (goal.measured, goal.met) == (p95, met)
    assert found.api
    assert found.api.scenarios[0].endpoints[0].name == "filters"


def test_each_ingestion_keeps_its_spread_effort_and_size() -> None:
    found = read_benchmarks(RESULTS).ingestion
    assert found
    saved = raw("ingestion_benchmark.json")["results"]
    for shown, entry in (
        (found.file_sizes[-1], saved["records: all"]),
        (found.ways_of_writing[0], saved["method: single inserts"]),
        (found.batch_sizes[0], saved["batch size: 500"]),
    ):
        assert shown.model_dump(exclude={"name"}) == {
            "records": entry["records"],
            "seconds": entry["seconds"],
            "records_per_second": entry["median_records_per_second"],
            "slowest": entry["slowest_records_per_second"],
            "fastest": entry["fastest_records_per_second"],
            "python_cpu_seconds": entry["python_cpu_seconds"],
            "database_cpu_seconds": entry["database_cpu_seconds"],
            "peak_memory_mb": entry["peak_memory_mb"],
            "stored_mb": pytest.approx(sum(entry["database_mb"].values()), abs=0.05),
        }
        assert shown.slowest < shown.records_per_second < shown.fastest


def test_a_request_without_work_is_not_an_endpoint() -> None:
    found = read_benchmarks(RESULTS).api
    assert found
    saved = raw("api_benchmark.json")["scenarios"]
    for scenario in found.scenarios:
        kinds = set(saved[scenario.name]["kinds"])
        assert kinds - {endpoint.name for endpoint in scenario.endpoints} == {"no work (/health)"}


def test_intervals_belong_to_their_method() -> None:
    found = read_benchmarks(RESULTS)
    assert found.detection
    assert found.forecasts
    best = found.detection.methods[0]
    saved = raw("anomaly_evaluation.json")["methods"]["as_shipped"]["at_least_10_records"]
    assert [best.f1_low, best.f1_high] == saved["f1_interval"]
    methods = raw("forecast_evaluation.json")["scenarios"]["demand_drops_30_percent"]["methods"]
    used = found.forecasts.scenarios[1].methods[0]
    assert [used.mape_low, used.mape_high] == methods["weekday_smoothing"]["target_mape_interval"]


def test_only_queries_with_an_index_in_the_schema_have_a_second_time() -> None:
    found = read_benchmarks(RESULTS).indexes
    assert found
    queries = {query.name: query for query in found.queries}
    saved = raw("index_benchmark.json")["queries"]
    assert (
        queries["daily_workload"].with_index_ms
        == saved["daily_workload"]["times_brin"]["median_ms"]
    )
    assert (
        queries["daily_workload"].without_index_ms == saved["daily_workload"]["none"]["median_ms"]
    )
    assert queries["yearly_workload"].with_index_ms is None
    assert queries["yearly_workload"].index is None
    assert "turnaround_joining_samples" not in queries


def test_the_method_in_use_comes_first_and_the_limit_is_not_a_method() -> None:
    found = read_benchmarks(RESULTS)
    assert found.detection
    assert [m.in_use for m in found.detection.methods] == [True] + [False] * 8
    assert found.forecasts
    for scenario in found.forecasts.scenarios:
        assert scenario.methods[0].name == "Weekday smoothing"
        assert [m.in_use for m in scenario.methods] == [True] + [False] * 9
        others = [m.mape for m in scenario.methods[1:]]
        assert others == sorted(others)


def test_nothing_measured_is_not_an_error(tmp_path: Path) -> None:
    found = read_benchmarks(tmp_path / "missing")
    assert found.model_dump() == {
        "goals": [], "ingestion": None, "api": None, "indexes": None, "detection": None,
        "forecasts": None,
    }  # fmt: skip


@pytest.mark.parametrize("content", ["", "{", "[]", "null", '{"date": "2026-12-30"}'])
def test_a_damaged_file_does_not_take_the_others_with_it(
    folder: Path, content: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Another test may have left the application's own level behind.
    caplog.set_level(logging.WARNING)
    (folder / "api_benchmark.json").write_text(content)
    found = read_benchmarks(folder)
    assert found.api is None
    assert found.ingestion
    assert found.indexes
    assert "response_time" not in {goal.name for goal in found.goals}
    assert "unreadable benchmark results" in caplog.text


def test_the_api_reads_the_folder_of_its_settings(folder: Path) -> None:
    change(folder / "index_benchmark.json", 7, "test_results_rows")
    app = create_app(make_settings("postgresql+psycopg://a:b@127.0.0.1:1/c", results_dir=folder))
    with TestClient(app) as client:
        answer = client.get(f"{P}/benchmarks")
    # It works without a database.
    assert answer.status_code == 200
    assert answer.json()["indexes"]["test_results"] == 7


def test_first_answers_go_from_nothing_in_memory_to_everything() -> None:
    found = read_benchmarks(RESULTS).api
    assert found
    saved = raw("api_benchmark.json")["first_answers"]["overview, year"]
    (year,) = [c for c in found.first_answers if c.question == "overview, year"]
    assert [(way.name, way.median_ms) for way in year.ways] == [
        ("Nothing in memory", saved["file cache empty too"]["median_ms"]),
        ("In the file cache", saved["PostgreSQL's memory empty"]["median_ms"]),
        ("In PostgreSQL's memory", saved["again"]["median_ms"]),
    ]
    assert found.measured_on.docker == "4 CPUs, 5.8 GB of memory"


# Response times


def test_percentiles_cover_only_the_latest_requests() -> None:
    recent = RecentRequests()
    for _ in range(KEPT):
        recent.add("GET", "/slow", 9_999, failed=True)
    for ms in range(1, KEPT + 1):
        recent.add("GET", "/slow", ms, failed=ms > KEPT - 3)
    recent.add("GET", "/fast", 2, failed=False)
    recent.add("POST", "/fast", 3, failed=False)
    slow, post, fast = recent.summary().routes
    assert (slow.requests, slow.server_errors) == (KEPT, 3)
    assert slow.p50_ms == pytest.approx(500.5)
    assert slow.p95_ms == pytest.approx(950.05, abs=0.1)
    assert slow.p99_ms == pytest.approx(990.01, abs=0.1)
    assert (post.method, post.p50_ms, post.p99_ms) == ("POST", 3, 3)
    assert (fast.method, fast.requests, fast.server_errors) == ("GET", 1, 0)


def test_requests_count_for_their_endpoint_and_not_for_their_address(
    offline_client: TestClient,
) -> None:
    for path in ("/api/v1/samples/A", "/api/v1/samples/B", "/api/v1/nothing", "/health", "/ready"):
        offline_client.get(path)
    routes = offline_client.get(f"{P}/response-times").json()["routes"]
    # Without a database, both requests failed. The others belong to no endpoint of the API.
    assert [(r["route"], r["requests"], r["server_errors"]) for r in routes] == [
        ("/samples/{code}", 2, 2)
    ]
    # This request is over now, so the next one can see it.
    routes = offline_client.get(f"{P}/response-times").json()["routes"]
    assert {
        "route": "/performance/response-times",
        "requests": 1,
        "server_errors": 0,
    }.items() <= next(r for r in routes if r["route"] == "/performance/response-times").items()


def test_a_crash_counts_as_an_error(
    offline_app: FastAPI, offline_client: TestClient, log_output: StringIO
) -> None:
    @offline_app.get("/api/v1/crash")
    def crash() -> None:
        raise RuntimeError

    assert offline_client.get("/api/v1/crash").status_code == 500
    (found,) = offline_client.get(f"{P}/response-times").json()["routes"]
    assert (found["route"], found["server_errors"]) == ("/crash", 1)
    assert "/api/v1/crash" in log_output.getvalue()


def test_a_refused_request_is_no_server_error_and_times_are_milliseconds(
    offline_app: FastAPI, offline_client: TestClient
) -> None:
    @offline_app.get("/api/v1/refused")
    def refuse() -> None:
        time.sleep(0.05)
        raise HTTPException(404)

    assert offline_client.get("/api/v1/refused").status_code == 404
    (found,) = offline_client.get(f"{P}/response-times").json()["routes"]
    assert (found["requests"], found["server_errors"]) == (1, 0)
    assert 50 <= found["p50_ms"] < 5_000


# Stored rows


@pytest.mark.integration
def test_stored_rows_and_speed_come_from_the_database(
    ingestion_db: IngestionDatabase, tmp_path: Path
) -> None:
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with TestClient(create_app(make_settings(ingestion_db.api_url))) as client:
        empty = client.get(f"{P}/database").json()
        assert {table["rows"] for table in empty["tables"]} == {0}
        assert empty["ingestion"] == {
            "files": 0, "records": 0, "active_seconds": 0, "records_per_second": None
        }  # fmt: skip

        with engine.begin() as connection:
            store_catalog(connection, read_catalog(DEFAULT_CATALOG))
        rows = [row(record_id="R-1"), row(record_id="R-2"), row(record_id="R-3", unit="")]
        (first,) = ingest(engine, [write(tmp_path / "a.jsonl", rows)])
        (second,) = ingest(engine, [write(tmp_path / "b.jsonl", rows[:1])])
        with engine.begin() as connection:
            connection.execute(text("UPDATE ingestion_runs SET active_seconds = 2 WHERE id = 1"))
            connection.execute(text("UPDATE ingestion_runs SET active_seconds = 0.5 WHERE id = 2"))
            # Not finished, so its speed is not known yet.
            connection.execute(
                text("INSERT INTO ingestion_runs (source_name, source_format, source_sha256,"
                     " received, accepted, active_seconds)"
                     " VALUES ('c.csv', 'csv', repeat('0', 64), 500, 500, 1)")
            )  # fmt: skip
            index_bytes = connection.scalar(
                text("SELECT sum(pg_total_relation_size(indexrelid)) FROM pg_index"
                     " WHERE indrelid = 'test_results'::regclass")
            )  # fmt: skip
        found = client.get(f"{P}/database").json()
    engine.dispose()
    assert (first.received, second.received) == (3, 1)
    assert found["ingestion"] == {
        "files": 2, "records": 4, "active_seconds": 2.5, "records_per_second": 1.6
    }  # fmt: skip
    tables = {table["name"]: table for table in found["tables"]}
    assert tables["test_results"]["rows"] == 2
    assert tables["rejected_records"]["rows"] == 1
    assert tables["ingestion_runs"]["rows"] == 3
    assert tables["test_results"]["table_bytes"] > 0
    assert tables["test_results"]["index_bytes"] == index_bytes
    assert found["database_bytes"] > sum(
        table["table_bytes"] + table["index_bytes"] for table in found["tables"]
    )
