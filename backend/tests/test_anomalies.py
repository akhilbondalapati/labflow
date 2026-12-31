"""Anomaly detection from the ingested file to the API."""

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text

from app.anomaly_detection import __main__ as command
from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.observations import load
from app.anomaly_detection.store import (
    DETECTION_LOCK,
    DetectionBusyError,
    _overlap,
    run_detection,
    version_of,
)
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from app.main import create_app
from app.models import DetectedAnomaly, ModelVersion
from tests.conftest import IngestionDatabase, make_settings, simulate

pytestmark = pytest.mark.integration

URL = "/api/v1/anomalies"
CONFIG = DetectionConfig()
CUT = 45  # days ingested first


@pytest.fixture(scope="module")
def days(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    """Sixty days of two laboratories, as one file per day of delivery."""
    out = simulate(
        tmp_path_factory.mktemp("anomalies") / "data",
        "--days", "60", "--laboratories", "2", "--seed", "11", "--partition", "day",
    )  # fmt: skip
    return sorted((out / "source").iterdir())


@pytest.fixture(scope="module")
def engine(ingestion_db: IngestionDatabase, days: list[Path]) -> Iterator[Engine]:
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


Stored = dict[int, dict[str, Any]]


def stored(engine: Engine) -> Stored:
    with engine.connect() as connection:
        rows = connection.execute(select(DetectedAnomaly.__table__)).mappings()
        return {row["id"]: dict(row) for row in rows}


@pytest.fixture(scope="module")
def history(engine: Engine, days: list[Path]) -> tuple[Stored, Stored]:
    """The alerts after 45 days, and after the remaining 15 arrived."""
    list(ingest(engine, days[:CUT]))
    run_detection(engine, CONFIG)
    before = stored(engine)
    list(ingest(engine, days[CUT:]))
    summary = run_detection(engine, CONFIG)
    after = stored(engine)
    assert summary.new == len(after) - len(before) > 0
    return before, after


@pytest.fixture
def client(ingestion_db: IngestionDatabase, history: tuple[Stored, Stored]) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(ingestion_db.api_url))) as client:
        yield client


def get(client: TestClient, path: str = "", **params: Any) -> Any:
    response = client.get(URL + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_new_data_never_changes_what_an_alert_said(history: tuple[Stored, Stored]) -> None:
    before, after = history
    assert len(before) >= 5
    for key, old in before.items():
        new = after[key]
        fixed = old.keys() - {"resolved_at", "severity", "evidence", "series"}
        assert {k: new[k] for k in fixed} == {k: old[k] for k in fixed}
        assert new["evidence"]["summary"] == old["evidence"]["summary"]
        assert old["resolved_at"] in (None, new["resolved_at"])


def test_alerts_that_come_later_were_found_later(history: tuple[Stored, Stored]) -> None:
    """Running it every day gives the same alerts as running it once at the end."""
    before, after = history
    cut = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=CUT)
    # Rows that were delivered late can still move an alert by a few hours.
    late = timedelta(hours=12)
    assert all(row["detected_at"] > cut - late for key, row in after.items() if key not in before)


@pytest.mark.usefixtures("history")
def test_running_again_changes_nothing(engine: Engine) -> None:
    before = stored(engine)
    assert run_detection(engine, CONFIG).new == 0
    assert stored(engine) == before


@pytest.mark.usefixtures("history")
def test_sending_rejected_rows_again_is_not_an_anomaly(
    engine: Engine, days: list[Path], tmp_path: Path
) -> None:
    """Someone corrects a few rows and sends everything once more, as one file."""
    header, *_ = days[0].read_bytes().splitlines(keepends=True)
    rows = [row for day in days for row in day.read_bytes().splitlines(keepends=True)[1:]]
    repeated = tmp_path / "everything.csv"
    repeated.write_bytes(header + b"".join(rows))
    before = stored(engine)
    (result,) = ingest(engine, [repeated])
    assert result.rejected > 100
    assert run_detection(engine, CONFIG).new == 0
    assert stored(engine) == before


def test_an_active_alert_is_closed_when_it_is_over(
    engine: Engine, history: tuple[Stored, Stored]
) -> None:
    _, after = history
    key, over = next((k, a["resolved_at"]) for k, a in after.items() if a["resolved_at"])
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE detected_anomalies SET resolved_at = NULL, severity = 'low' WHERE id = :id"
            ),
            {"id": key},
        )
    assert run_detection(engine, CONFIG).new == 0
    assert stored(engine)[key] == after[key]
    assert over is not None


def test_only_alerts_that_last_at_the_same_time_are_the_same() -> None:
    day = datetime(2026, 3, 1, tzinfo=UTC)

    def alert(found: int, over: int | None, window: int = 1) -> Any:
        return SimpleNamespace(
            window_start=day + timedelta(hours=found - window),
            detected_at=day + timedelta(hours=found),
            resolved_at=None if over is None else day + timedelta(hours=over),
        )

    old = alert(10, 20)
    assert _overlap(old, alert(12, 30))
    assert _overlap(old, alert(5, None))
    assert _overlap(alert(10, None), alert(40, 50))
    assert not _overlap(old, alert(20, 30))
    assert not _overlap(old, alert(30, None, window=72))  # looks back into the first one
    assert not _overlap(old, alert(5, 10))


@pytest.mark.usefixtures("history")
def test_the_unfinished_hour_is_left_for_the_next_time(engine: Engine) -> None:
    with engine.connect() as connection:
        data = load(connection)
        last = connection.scalar(text("SELECT max(arrived_at) FROM test_results"))
    assert data is not None
    assert last is not None
    assert data.at(data.hours) <= last
    assert max(np.nanmax(t) for t in (data.arrived, data.started, data.ended)) <= data.hours


@pytest.mark.usefixtures("history")
def test_other_settings_are_another_version(engine: Engine, client: TestClient) -> None:
    default = get(client, limit=200)
    strict = CONFIG.model_copy(
        update={"turnaround_time": CONFIG.turnaround_time.model_copy(update={"threshold": 29.0})}
    )
    assert version_of(strict) != version_of(CONFIG) == version_of(DetectionConfig())
    run_detection(engine, strict)
    changed = get(client, limit=200)
    assert changed["detector"]["version"] == version_of(strict)
    assert len(changed["items"]) < len(default["items"])
    run_detection(engine, CONFIG)  # The API shows the latest run, not the newest settings.
    assert get(client, limit=200)["items"] == default["items"]
    with engine.connect() as connection:
        models = connection.execute(select(ModelVersion.__table__).order_by(ModelVersion.id)).all()
    assert [m.version for m in models] == [version_of(CONFIG), version_of(strict)]
    assert models[1].parameters["turnaround_time"]["threshold"] == 29
    assert models[0].trained_from is None


@pytest.mark.usefixtures("history")
def test_an_alert_that_the_data_no_longer_supports_is_closed(engine: Engine) -> None:
    with engine.begin() as connection:
        key = connection.execute(
            text("""INSERT INTO detected_anomalies (model_version_id, category, severity,
                      laboratory_id, department_id, window_start, window_end, detected_at, score,
                      observed, expected, evidence)
                    SELECT id, 'workload', 'high', 1, 1, '2026-01-20', '2026-01-20 05:00',
                      '2026-01-20 05:00', 5, 9, 1, '{"summary": "wrong", "window_hours": 5,
                       "peak": {"at": "2026-01-20T05:00:00Z", "score": 5, "observed": 9,
                       "expected": 1}}'
                    FROM model_versions ORDER BY id LIMIT 1 RETURNING id""")
        ).scalar_one()
    checked = run_detection(engine, CONFIG).checked_until
    assert stored(engine)[key]["resolved_at"] == checked
    assert stored(engine)[key]["evidence"]["summary"] == "wrong"


def test_the_restricted_role_and_an_empty_database(
    ingestion_db: IngestionDatabase, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, history: tuple[Stored, Stored],
) -> None:  # fmt: skip
    monkeypatch.setenv("LABFLOW_DATABASE_URL", ingestion_db.api_url)
    assert command.main([]) == 0
    assert "0 new" in capsys.readouterr().out
    assert command.main(["--config", str(tmp_path / "missing.toml")]) == 1
    (tmp_path / "bad.toml").write_text("threshold = ")
    assert command.main(["--config", str(tmp_path / "bad.toml")]) == 1
    monkeypatch.setenv("LABFLOW_DATABASE_URL", "postgresql+psycopg://x:secret@127.0.0.1:1/x")
    assert command.main([]) == 1
    errors = capsys.readouterr().err
    assert errors.count("error: ") == 3
    assert "secret" not in errors


@pytest.mark.usefixtures("history")
def test_two_detections_cannot_run_at_once(engine: Engine) -> None:
    with engine.connect() as other:
        other.execute(select(func.pg_advisory_lock(DETECTION_LOCK)))
        with pytest.raises(DetectionBusyError):
            run_detection(engine, CONFIG)
        other.execute(select(func.pg_advisory_unlock(DETECTION_LOCK)))
    results: list[Any] = []

    def run() -> None:
        try:
            results.append(run_detection(engine, CONFIG).new)
        except DetectionBusyError:
            results.append("busy")

    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert set(results) <= {0, "busy"}
    assert 0 in results


# API


def test_alerts_are_listed_newest_first_in_pages(client: TestClient, engine: Engine) -> None:
    everything = get(client, limit=200)["items"]
    moments = [item["detected_at"] for item in everything]
    assert moments == sorted(moments, reverse=True)
    walked: list[Any] = []
    after: dict[str, Any] = {}
    while True:
        page = get(client, limit=3, **after)
        walked += page["items"]
        if page["next_after"] is None:
            break
        after = {"after": page["next_after"]}
    assert walked == everything


def test_filters(client: TestClient) -> None:
    everything = get(client, limit=200)["items"]

    def check(expected: Any, **params: Any) -> None:
        wanted = [item for item in everything if expected(item)]
        assert wanted, params
        assert get(client, limit=200, **params)["items"] == wanted

    check(lambda i: i["laboratory"] == "LAB-02", laboratory="LAB-02")
    check(lambda i: i["department"] == "hematology", department="hematology")
    code = next(i["instrument"] for i in everything if i["instrument"])
    check(lambda i: i["instrument"] == code, instrument=code)
    check(lambda i: i["category"] == "turnaround_time", category="turnaround_time")
    check(lambda i: i["severity"] == "high", severity="high")
    check(lambda i: i["resolved_at"] is not None, active="false")
    day = everything[len(everything) // 2]["detected_at"][:10]
    check(lambda i: i["detected_at"][:10] == day, start_date=day, end_date=day)
    active = get(client, active="true")["items"]
    assert active == [i for i in everything if i["resolved_at"] is None]


def test_one_alert_explains_itself(client: TestClient) -> None:
    for item in get(client, limit=200)["items"]:
        detail = get(client, f"/{item['id']}")
        assert {k: detail[k] for k in item} == item
        assert detail["window_start"] < detail["window_end"] <= detail["detected_at"]
        assert detail["peak"]["score"] >= detail["rule"]["threshold"]
        assert detail["details"]["window_hours"] > 0
        if item["summary"] == "wrong":  # stored by a test above, not found by the detectors
            assert detail["series"] is None
            continue
        raised = [p for p in detail["series"] if p["at"] == detail["detected_at"]]
        assert [p["observed"] for p in raised] == [detail["observed"]]
        assert [p["expected"] for p in raised] == [detail["expected"]]
        assert detail["detector"]["version"] == version_of(CONFIG)
        for other in detail["related"]:
            assert other["id"] != item["id"]
            assert (other["laboratory"], other["department"]) == (
                item["laboratory"], item["department"],
            )  # fmt: skip


@pytest.mark.usefixtures("history")
def test_alerts_from_before_the_series_was_stored_get_one(
    client: TestClient, engine: Engine
) -> None:
    before = stored(engine)
    key = next(i["id"] for i in get(client)["items"] if before[i["id"]]["series"])
    with engine.begin() as connection:
        query = "UPDATE detected_anomalies SET series = NULL WHERE id = :id"
        connection.execute(text(query), {"id": key})
    assert get(client, f"/{key}")["series"] is None
    assert run_detection(engine, CONFIG).new == 0
    assert stored(engine) == before


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("category=bad_luck", "query.category"), ("severity=extreme", "query.severity"),
        ("laboratory=LAB-99", "query.laboratory"), ("instrument=x", "query.instrument"),
        ("limit=201", "query.limit"), ("activ=true", "query.activ"),
    ],
)  # fmt: skip
def test_impossible_filters(client: TestClient, query: str, field: str) -> None:
    response = client.get(f"{URL}?{query}")
    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == [field]


def test_an_unknown_alert_is_not_found(client: TestClient) -> None:
    assert client.get(f"{URL}/999999").status_code == 404


def test_nothing_was_checked_yet(ingestion_db: IngestionDatabase, engine: Engine) -> None:
    """Last in this file, because it empties the database."""
    ingestion_db.clear()
    summary = run_detection(engine, CONFIG)
    assert summary.checked_until is None
    assert command.describe(summary).startswith("Nothing has been ingested")
    with TestClient(create_app(make_settings(ingestion_db.api_url))) as client:
        assert get(client) == {"items": [], "next_after": None, "detector": None}
    assert json.loads(json.dumps(stored(engine))) == {}
