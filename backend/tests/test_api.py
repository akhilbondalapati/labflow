"""How the versioned API behaves: small cases with known answers, paging, and bad requests."""

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text

from app.api.dependencies import MAX_PAGE
from app.api.records import MAX_RAW
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from app.main import create_app
from tests.conftest import IngestionDatabase, make_settings
from tests.test_ingestion import write
from tests.test_validation import row

pytestmark = pytest.mark.integration

A = "/api/v1/analytics"
DAY = {"start_date": "2026-03-02", "end_date": "2026-03-02"}


@pytest.fixture
def db(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


@pytest.fixture
def app(ingestion_db: IngestionDatabase, db: Engine) -> FastAPI:
    return create_app(make_settings(ingestion_db.api_url))


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


def get(client: TestClient, path: str, **params: Any) -> Any:
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def run(n: int, start: str, end: str, status: str = "completed", **changes: str) -> dict[str, str]:
    """A test on 2 March that arrived at 08:00 and ran from `start` to `end`."""
    return row(
        status,
        record_id=f"REC-{n}",
        sample_id=f"SMP-{n}",
        started_at=f"2026-03-02T{start}:00Z",
        completed_at=f"2026-03-02T{end}:00Z",
        **changes,
    )


# Known answers


def test_runs_at_the_same_time_are_not_added_up(
    client: TestClient, db: Engine, tmp_path: Path
) -> None:
    rows = [
        run(1, "09:00", "10:00"),
        run(2, "09:30", "10:30"),  # overlaps the first by half an hour
        run(3, "09:10", "09:20"),  # inside the first
        run(4, "12:00", "12:30", "failed"),  # a failed run occupies the instrument too
        run(5, "12:30", "12:45"),  # follows without a gap
    ]
    list(ingest(db, [write(tmp_path / "a.jsonl", rows)]))
    (item,) = get(client, f"{A}/utilization", instrument="LAB-01-CHE-01", **DAY)["items"]
    assert item["busy_minutes"] == 90 + 45
    assert item["utilization"] == round(135 / 1440, 4)
    assert (item["completed"], item["failed"], item["error_rate"]) == (4, 1, 0.2)


def test_the_backlog_is_known_for_any_past_moment(
    client: TestClient, db: Engine, tmp_path: Path
) -> None:
    queued = row("queued", record_id="REC-8", sample_id="SMP-8")
    started = row("in_progress", record_id="REC-9", sample_id="SMP-9")
    rows = [run(1, "09:00", "11:00"), run(2, "10:00", "10:30"), queued, started]
    list(ingest(db, [write(tmp_path / "a.jsonl", rows)]))
    (series,) = get(client, f"{A}/throughput", interval="hour", **DAY)["series"]
    # A test that ends exactly at 11:00 belongs to the interval that starts then.
    assert [p["backlog"] for p in series["points"][7:13]] == [0, 4, 4, 3, 2, 2]
    overview = get(client, f"{A}/overview", **DAY)
    assert overview["backlog"] == {"as_of": "2026-03-03T00:00:00Z", "waiting": 1, "running": 1}


def test_midnight_belongs_to_the_new_day(client: TestClient, db: Engine, tmp_path: Path) -> None:
    late = row(
        arrived_at="2026-03-02T23:59:59Z",
        started_at="2026-03-02T23:59:59Z",
        completed_at="2026-03-03T00:00:00Z",
    )
    list(ingest(db, [write(tmp_path / "a.jsonl", [late])]))
    first = get(client, f"{A}/overview", **DAY)
    assert (first["arrived"], first["completed"], first["backlog"]["running"]) == (1, 0, 1)
    second = get(client, f"{A}/overview", start_date="2026-03-03", end_date="2026-03-03")
    assert (second["arrived"], second["completed"], second["backlog"]["running"]) == (0, 1, 0)
    # The offered period ends with the last arrival, although a test ended later.
    assert get(client, f"{A}/filters")["data"] == DAY


def test_a_file_ingested_again_does_not_count_its_rejections_twice(
    client: TestClient, db: Engine, tmp_path: Path
) -> None:
    rows = [row(), row(record_id="REC-2", unit="??"), row(record_id="REC-3", unit="??")]
    source = write(tmp_path / "a.jsonl", rows)

    def quality() -> tuple[int, int]:
        answer = get(client, f"{A}/data-quality", **DAY)
        return answer["accepted"], answer["rejected"]

    list(ingest(db, [source]))
    assert quality() == (1, 2)
    list(ingest(db, [source], again=True))
    assert quality() == (1, 2)
    # A repetition that did not get to the end has not judged every row yet.
    list(ingest(db, [source], again=True))
    with db.begin() as connection:
        connection.execute(
            text("""UPDATE ingestion_runs SET status = 'failed', error = 'interrupted'
                    WHERE id = (SELECT max(id) FROM ingestion_runs)""")
        )
        connection.execute(
            text("""UPDATE rejected_records SET occurred_at = NULL
                    WHERE ingestion_run_id = (SELECT max(id) FROM ingestion_runs)""")
        )
    assert quality() == (1, 2)


def test_rows_too_damaged_to_place_are_reported(
    client: TestClient, db: Engine, tmp_path: Path
) -> None:
    rows: list[dict[str, str] | str] = [
        row(unit="??"),
        row(unit="??", instrument_id="LAB-01-CHE-1"),  # an unknown instrument
        row(unit="??", instrument_id="LAB-01-CHE-02"),
        "{broken",  # no time, no place
    ]
    list(ingest(db, [write(tmp_path / "a.jsonl", rows)]))
    everything = get(client, f"{A}/data-quality", **DAY)
    assert (everything["rejected"], everything["unattributed"]) == (3, 1)
    one = get(client, f"{A}/data-quality", instrument="LAB-01-CHE-01", **DAY)
    assert (one["rejected"], one["unattributed"]) == (1, 2)
    other_day = {"start_date": "2026-03-01", "end_date": "2026-03-01"}
    other = get(client, f"{A}/data-quality", instrument="LAB-01-CHE-01", **other_day)
    assert (other["rejected"], other["unattributed"]) == (0, 1)


def test_an_empty_database_gives_empty_answers(client: TestClient) -> None:
    assert get(client, f"{A}/filters")["data"] is None
    overview = get(client, f"{A}/overview")
    assert overview["arrived"] == 0
    assert overview["turnaround_minutes"] == {"mean": None, "median": None, "p95": None}
    assert overview["acceptance_rate"] is None
    for path in ("throughput", "turnaround-times", "utilization", "data-quality"):
        get(client, f"{A}/{path}")
    for path in ("samples", "ingestion/jobs"):
        assert get(client, f"/api/v1/{path}") == {"items": [], "next_after": None}


# Lists


def read_all(client: TestClient, path: str, limit: int, **params: Any) -> list[Any]:
    items: list[Any] = []
    after: dict[str, int] = {}
    for _ in range(200):
        page = get(client, path, limit=limit, **after, **params)
        assert 0 < len(page["items"]) <= limit
        items += page["items"]
        if page["next_after"] is None:
            return items
        after = {"after": page["next_after"]}
    raise AssertionError("the pages never end")


@pytest.fixture
def filled(db: Engine, tmp_path: Path) -> None:
    for day in range(6):
        rows: list[dict[str, str] | str] = [run(10 * day + n, "09:00", "10:00") for n in range(4)]
        rows += [row(record_id=f"BAD-{day}-{n}", unit="??") for n in range(5)]
        rows.append(run(10 * day, "09:00", "10:00") | {"record_id": f"SECOND-{day}"})
        list(ingest(db, [write(tmp_path / f"{day}.jsonl", rows)]))


@pytest.mark.usefixtures("filled")
@pytest.mark.parametrize(
    ("path", "key", "total"),
    [
        ("samples", "code", 24),
        ("instruments", "code", 24),
        ("ingestion/jobs", "id", 6),
        ("ingestion/jobs/2/errors", "source_line", 5),
        ("analytics/utilization", "instrument", 24),
    ],
)
def test_pages_together_hold_every_item_once(
    client: TestClient, path: str, key: str, total: int
) -> None:
    # Page sizes that divide the total exactly could end with an empty page.
    pages = [read_all(client, f"/api/v1/{path}", limit) for limit in (1, 4, 5, 6, 200)]
    assert all(page == pages[0] for page in pages)
    assert len({item[key] for item in pages[0]}) == len(pages[0]) == total


def test_every_list_is_paged_and_bounded(app: FastAPI) -> None:
    """Any list that is not paged must be here, with the reason why it cannot grow large."""
    bounded = {
        "FilterOptions": "the catalog",
        "Throughput": "MAX_POINTS",
        "TurnaroundTimes": "the catalog, and a fixed number of bins",
        "DataQuality": "MAX_DAYS, and the known reasons",
        "SampleDetail": "the tests of one sample",
        "IngestionJobDetail": "the known reasons",
        "Overview": "no list",
        "AnomalyDetail": "MAX_RELATED, and one number for each hour of one alert",
        "Forecasts": "the catalog, and 35 days for each place",
        "ForecastEvaluation": "the known measures and levels",
        "Benchmarks": "the results that belong to this version",
        "DatabaseFigures": "the tables",
        "ResponseTimes": "the endpoints",
    }
    document = app.openapi()
    for path, methods in document["paths"].items():
        if not path.startswith("/api/v1"):
            continue
        # The only thing that can be changed from outside is what was uploaded.
        assert set(methods) == ({"get", "post"} if path == "/api/v1/ingestion/jobs" else {"get"})
        schema = methods["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        name = schema["$ref"].rsplit("/", 1)[1]
        if name in bounded:
            continue
        assert "next_after" in document["components"]["schemas"][name]["properties"], path
        (limit,) = [p for p in methods["get"]["parameters"] if p["name"] == "limit"]
        assert limit["schema"]["maximum"] == MAX_PAGE


@pytest.mark.usefixtures("filled")
def test_a_page_of_samples_needs_the_same_queries_whatever_its_length(
    app: FastAPI, client: TestClient
) -> None:
    statements: list[str] = []
    event.listen(
        app.state.engine, "before_cursor_execute", lambda *args: statements.append(args[2])
    )
    lengths = []
    for limit in (1, 20):
        statements.clear()
        assert len(get(client, "/api/v1/samples", limit=limit)["items"]) == limit
        lengths.append(len(statements))
    assert lengths[0] == lengths[1] <= 3


@pytest.mark.usefixtures("filled")
def test_list_filters(client: TestClient) -> None:
    def codes(path: str, key: str, **params: Any) -> list[Any]:
        return [item[key] for item in get(client, f"/api/v1/{path}", limit=200, **params)["items"]]

    assert codes("instruments", "code", laboratory="LAB-02", department="hematology") == [
        "LAB-02-HEM-01", "LAB-02-HEM-02",
    ]  # fmt: skip
    assert len(codes("samples", "code", laboratory="LAB-01", start_date="2026-03-02")) == 24
    assert codes("samples", "code", laboratory="LAB-02") == []
    assert codes("samples", "code", end_date="2026-03-01") == []
    assert len(codes("samples", "code", end_date="2026-03-02")) == 24
    assert codes("ingestion/jobs", "id", status="failed") == []
    assert len(codes("ingestion/jobs", "id", status="succeeded")) == 6
    assert codes("ingestion/jobs/1/errors", "source_line", reason="missing_field") == []
    assert len(codes("ingestion/jobs/1/errors", "source_line", reason="unknown_unit")) == 5


@pytest.mark.usefixtures("filled")
def test_sample_detail(client: TestClient) -> None:
    listed = {s["code"]: s for s in get(client, "/api/v1/samples")["items"]}
    assert (listed["SMP-10"]["tests"], listed["SMP-10"]["open_tests"]) == (2, 0)
    sample = get(client, "/api/v1/samples/SMP-10")
    assert [t["record_id"] for t in sample["results"]] == ["REC-10", "SECOND-1"]
    assert sample["laboratory"] == "LAB-01"
    assert sample["results"][0] | {"started_at": 0, "completed_at": 0} == {
        "record_id": "REC-10", "test": "GLU", "category": "Metabolic",
        "department": "clinical chemistry", "status": "completed", "started_at": 0,
        "completed_at": 0, "value": 92.0, "unit": "mg/dL", "reference_low": 70.0,
        "reference_high": 99.0, "qc_status": "pass", "instrument": "LAB-01-CHE-01",
        "instrument_status": "ok", "reagent_batch": "RB-1",
    }  # fmt: skip


def test_ingestion_job_and_its_errors(client: TestClient, db: Engine, tmp_path: Path) -> None:
    long = row(record_id="REC-2", unit="??", sample_id="S" * 3_000)
    rows: list[dict[str, str] | str] = [row(), long, "{broken"]
    list(ingest(db, [write(tmp_path / "a.jsonl", rows)]))
    (listed,) = get(client, "/api/v1/ingestion/jobs")["items"]
    job = get(client, f"/api/v1/ingestion/jobs/{listed['id']}")
    assert job.pop("reasons") == {"invalid_identifier": 1, "malformed_row": 1}
    assert job == listed
    assert (job["received"], job["accepted"], job["rejected"]) == (3, 1, 2)
    assert job["records_per_second"] == pytest.approx(3 / job["active_seconds"], rel=0.01)
    first, second = get(client, f"/api/v1/ingestion/jobs/{listed['id']}/errors")["items"]
    assert first["raw"] == json.dumps(long)[:MAX_RAW]
    assert first["raw_truncated"]
    assert {"code": "unknown_unit", "field": "unit"} in first["errors"]
    assert second == {
        "source_line": 3, "reason": "malformed_row", "raw": "{broken", "raw_truncated": False,
        "errors": [{"code": "malformed_row", "field": None}],
    }  # fmt: skip


# Bad requests


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("analytics/overview?laboratory=LAB-99", "query.laboratory"),
        ("analytics/overview?department=astrology", "query.department"),
        ("analytics/overview?instrument=LAB-01-CHE-1", "query.instrument"),
        ("analytics/overview?test_category=magic", "query.test_category"),
        ("analytics/overview?departmnt=hematology", "query.departmnt"),
        ("analytics/overview?laboratory=", "query.laboratory"),
        ("analytics/overview?laboratory=%00", "query.laboratory"),
        ("analytics/overview?start_date=yesterday", "query.start_date"),
        ("analytics/overview?end_date=9999-12-31", "query.end_date"),
        ("analytics/overview?end_date=0001-01-01", "query.end_date"),
        ("analytics/overview?start_date=2026-03-02&end_date=2026-03-01", "query"),
        ("analytics/overview?start_date=2025-01-01&end_date=2026-01-02", "query.start_date"),
        ("analytics/overview?start_date=2998-01-01", "query.start_date"),
        ("analytics/throughput?interval=minute", "query.interval"),
        ("analytics/throughput?interval=hour&start_date=2025-01-01&end_date=2025-12-31",
         "query.interval"),
        ("analytics/throughput?group_by=color", "query.group_by"),
        ("analytics/data-quality?test_category=Electrolytes", "query.test_category"),
        ("samples?limit=0", "query.limit"),
        ("samples?limit=201", "query.limit"),
        ("samples?after=-1", "query.after"),
        ("samples?after=9223372036854775808", "query.after"),
        ("samples/%00", "path.code"),
        ("instruments?laboratory=LAB-99", "query.laboratory"),
        ("ingestion/jobs?status=lost", "query.status"),
        ("ingestion/jobs/9223372036854775808", "path.job_id"),
    ],
)  # fmt: skip
def test_impossible_requests_name_the_parameter(client: TestClient, path: str, field: str) -> None:
    response = client.get(f"/api/v1/{path}")
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert [detail["field"] for detail in error["details"]] == [field]


@pytest.mark.parametrize("path", ["samples/x", "ingestion/jobs/1", "ingestion/jobs/1/errors"])
def test_unknown_records_are_not_found(client: TestClient, path: str) -> None:
    response = client.get(f"/api/v1/{path}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# Reliability


def test_a_missing_database_gives_503_without_details(offline_client: TestClient) -> None:
    response = offline_client.get(f"{A}/overview")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "127.0.0.1" not in response.text


def test_a_slow_query_gives_503(ingestion_db: IngestionDatabase, db: Engine) -> None:
    settings = make_settings(ingestion_db.api_url, db_statement_timeout_ms=200)
    owner = create_engine(ingestion_db.owner_url)
    with TestClient(create_app(settings)) as client, owner.connect() as blocking:
        blocking.execute(text("LOCK TABLE test_results"))
        response = client.get(f"{A}/overview", params=DAY)
        blocking.rollback()
    owner.dispose()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "query_timeout"


def test_an_answer_is_one_snapshot(
    app: FastAPI, client: TestClient, db: Engine, tmp_path: Path
) -> None:
    """Rows that are ingested while an answer is being calculated must not show up in half of it."""
    source = write(tmp_path / "a.jsonl", [run(n, "09:00", "10:00") for n in range(20)])
    ingested = threading.Event()

    def ingest_after_the_totals(*args: Any) -> None:
        if not ingested.is_set() and "FROM daily_tests" in args[2]:
            list(ingest(db, [source]))
            ingested.set()

    event.listen(app.state.engine, "after_cursor_execute", ingest_after_the_totals)
    before = get(client, f"{A}/overview", **DAY)
    assert ingested.is_set()
    # The samples are counted later, from the results themselves.
    assert (before["completed"], before["samples_processed"]) == (0, 0)
    after = get(client, f"{A}/overview", **DAY)
    assert (after["completed"], after["samples_processed"]) == (20, 20)
