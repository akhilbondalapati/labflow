"""Forecasts from the ingested file to the API."""

import csv
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text

from app.forecasting import __main__ as command
from app.forecasting.config import ForecastConfig
from app.forecasting.history import Series, last_complete_day, load, load_all
from app.forecasting.store import (
    FORECAST_LOCK,
    ForecastBusyError,
    ForecastSummary,
    run_forecast,
    version_of,
)
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from app.main import create_app
from app.models import Department, ForecastRun, Instrument, Laboratory, Measure
from tests.conftest import SIMULATION, IngestionDatabase, make_settings, simulate

pytestmark = pytest.mark.integration

URL = "/api/v1/forecasts"
CONFIG = ForecastConfig()
START = date(2026, 1, 1)
DAYS = 80
CUT = 73  # days ingested first


@pytest.fixture(scope="module")
def days(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    """Two laboratories without damaged or late rows, as one file per day."""
    out = simulate(
        tmp_path_factory.mktemp("forecasts") / "data", "--config",
        str(SIMULATION / "configs" / "clean.toml"), "--days", str(DAYS), "--laboratories", "2",
        "--seed", "12", "--partition", "day",
    )  # fmt: skip
    return sorted((out / "source").iterdir())


@pytest.fixture(scope="module")
def engine(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url, connect_args={"options": "-c timezone=UTC"})
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    yield engine
    engine.dispose()


def client_of(ingestion_db: IngestionDatabase) -> TestClient:
    return TestClient(create_app(make_settings(ingestion_db.api_url)))


def get(client: TestClient, path: str = "", **params: Any) -> Any:
    response = client.get(URL + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def answers(
    engine: Engine, ingestion_db: IngestionDatabase, days: list[Path]
) -> tuple[Any, Any, list[ForecastSummary]]:
    """What the API said before and after the last week of data arrived and was forecast."""
    with client_of(ingestion_db) as client:
        list(ingest(engine, days[:CUT]))
        assert get(client) == {"measure": "tests", "run": None, "series": []}
        assert get(client, "/evaluation") == {"run": None, "levels": []}
        first = run_forecast(engine, CONFIG)
        before = get(client, group_by="instrument")
        list(ingest(engine, days[CUT:]))
        later = get(client, group_by="instrument")  # new data, but still the old forecast
        second = run_forecast(engine, CONFIG)
    return before, later, [first, second]


@pytest.fixture
def client(ingestion_db: IngestionDatabase, answers: Any) -> Iterator[TestClient]:
    with client_of(ingestion_db) as client:
        yield client


@pytest.mark.usefixtures("answers")
def test_daily_counts_agree_with_the_source_files(engine: Engine, days: list[Path]) -> None:
    """Counted a second time in plain Python, from files and without SQL."""
    tests: defaultdict[tuple[Any, ...], int] = defaultdict(int)
    samples: defaultdict[tuple[Any, ...], set[str]] = defaultdict(set)
    for path in days:
        with path.open(newline="") as file:
            for row in csv.DictReader(file):
                arrived = datetime.fromisoformat(row["arrived_at"]).astimezone(UTC)
                day = (arrived.date() - START).days
                lab, department = row["laboratory_id"], row["department"]
                instrument, category = row["instrument_id"], row["test_category"]
                keys: list[tuple[Any, ...]] = [
                    (None, None), (lab, None), (None, department), (lab, department),
                ]  # fmt: skip
                for key in keys:
                    tests[(*key, None, None, day)] += 1
                    samples[(*key, None, None, day)].add(row["sample_id"])
                tests[(None, None, None, category, day)] += 1
                tests[(lab, None, None, category, day)] += 1
                if instrument:
                    tests[(lab, department, instrument, None, day)] += 1
    with engine.connect() as connection:
        history = load_all(connection)
        labs, departments, instruments = (
            {row[0]: row[1] for row in connection.execute(select(model.id, name))}
            for model, name in (
                (Laboratory, Laboratory.code), (Department, Department.name),
                (Instrument, Instrument.code),
            )
        )  # fmt: skip
    assert history is not None
    assert (history.first_day, history.last_day) == (START, START + timedelta(days=DAYS - 1))
    found: dict[Measure, dict[tuple[Any, ...], int]] = {m: {} for m in Measure}
    for s, counts in history.counts.items():
        name = (
            labs.get(s.laboratory_id or 0), departments.get(s.department_id or 0),
            instruments.get(s.instrument_id or 0), s.test_category,
        )  # fmt: skip
        found[s.measure] |= {(*name, int(d)): int(counts[d]) for d in np.flatnonzero(counts)}
    assert found[Measure.TESTS] == dict(tests)
    assert found[Measure.SAMPLES] == {key: len(codes) for key, codes in samples.items()}
    assert len(history.counts) == (1 + 2 + 4 + 8) * 2 + 11 + 22 + 16


@pytest.mark.usefixtures("answers")
def test_a_shorter_period_has_the_same_counts(engine: Engine) -> None:
    with engine.connect() as connection:
        everything = load_all(connection)
        part = load(connection, START + timedelta(days=10), START + timedelta(days=19))
    assert everything is not None
    assert part.counts.keys() == everything.counts.keys()
    for series, counts in part.counts.items():
        assert counts.tolist() == everything.counts[series][10:20].tolist()


def test_a_forecast_is_later_shown_next_to_what_happened(answers: Any) -> None:
    before, later, _ = answers
    assert before["run"]["trained_to"] == str(START + timedelta(days=CUT - 1))
    assert later["run"] == before["run"]
    assert len(before["series"]) == 16
    for old, new in zip(before["series"], later["series"], strict=True):
        assert [d["actual"] for d in old["forecast"]] == [None] * 7
        assert all(isinstance(d["actual"], int) for d in new["forecast"])
        assert [d | {"actual": None} for d in new["forecast"]] == old["forecast"]
        assert new["past"] == old["past"]


def test_the_backtest_repeats_what_was_really_forecast(client: TestClient, answers: Any) -> None:
    """The strongest check against looking ahead: the first run could not know the last week."""
    _, later, _ = answers
    now = get(client, group_by="instrument")
    assert now["run"]["trained_to"] == str(START + timedelta(days=DAYS - 1))
    for old, new in zip(later["series"], now["series"], strict=True):
        assert new["past"][-7:] == old["forecast"]
        assert len(new["forecast"]) == 7


def test_accuracy_is_stored_for_every_level(client: TestClient, answers: Any) -> None:
    _, _, (first, second) = answers
    assert first.stored
    assert second.stored
    assert (second.series, second.too_short, second.empty_days) == (79, 0, 0)
    evaluation = get(client, "/evaluation")
    assert evaluation["run"]["coverage"] == 0.9
    assert evaluation["run"]["required_history_days"] == 56
    levels = {(e["measure"], e["level"]): e for e in evaluation["levels"]}
    assert len(levels) == 7 + 4
    assert levels["tests", "instrument"]["series"] == 16
    for entry in levels.values():
        assert entry["mae"] < entry["seasonal_naive_mae"]
        assert entry["mae"] <= entry["rmse"]
        # Only 24 different days are scored here. test_forecasting.py checks coverage closely.
        assert 0.6 < entry["interval_coverage"] <= 1
    total = get(client)["series"][0]["accuracy"]
    assert total.items() <= levels["tests", "total"].items()


@pytest.mark.usefixtures("answers")
def test_running_again_stores_nothing_until_something_changes(engine: Engine) -> None:
    def runs() -> list[tuple[int, str]]:
        with engine.connect() as connection:
            return [
                (row.id, row.version)
                for row in connection.execute(
                    text("""SELECT r.id, m.version FROM forecast_runs r
                            JOIN model_versions m ON m.id = r.model_version_id ORDER BY r.id""")
                )
            ]

    before = runs()
    assert len(before) == 2
    assert not run_forecast(engine, CONFIG).stored
    assert runs() == before
    other = CONFIG.model_copy(update={"half_life_days": 14.0})
    assert run_forecast(engine, other).stored
    assert run_forecast(engine, CONFIG).stored  # the latest run is the one that is shown
    assert [version for _, version in runs()[2:]] == [version_of(other), version_of(CONFIG)]


def test_each_level_can_be_asked_for(client: TestClient, engine: Engine) -> None:
    whole = get(client)["series"]
    assert [s["group"] for s in whole] == [None]
    assert [s["group"] for s in get(client, group_by="laboratory")["series"]] == [
        "LAB-01", "LAB-02"
    ]  # fmt: skip
    departments = get(client, group_by="department")["series"]
    assert departments[0]["group"] == "hematology"
    categories = get(client, group_by="test_category", laboratory="LAB-02")["series"]
    assert len(categories) == 11
    one = get(client, instrument="LAB-01-HEM-01")["series"][0]
    same = get(client, group_by="instrument", laboratory="LAB-01", department="hematology")
    assert [s["group"] for s in same["series"]] == ["LAB-01-HEM-01", "LAB-01-HEM-02"]
    assert same["series"][0] | {"group": None} == one
    # What happened adds up, and never comes from another level.
    for parts in (departments, get(client, group_by="test_category")["series"]):
        for day in range(-7, 0):
            assert sum(p["past"][day]["actual"] for p in parts) == whole[0]["past"][day]["actual"]
    samples = get(client, measure="samples", laboratory="LAB-01", department="immunology")
    assert samples["measure"] == "samples"
    day = samples["series"][0]["past"][-1]
    with engine.connect() as connection:
        expected = connection.scalar(
            text("""SELECT count(DISTINCT sample_id) FROM test_results
                    WHERE laboratory_id = 1 AND department_id = 3
                      AND arrived_at >= :day AND arrived_at < cast(:day AS date) + 1"""),
            {"day": day["date"]},
        )
    assert day["actual"] == expected


@pytest.mark.parametrize(
    ("query", "field", "message"),
    [
        ("laboratory=LAB-99", "laboratory", "unknown laboratory"),
        ("test_category=x", "test_category", "unknown test category"),
        ("measure=patients", "measure", "'tests' or 'samples'"),
        ("group=laboratory", "group", "Extra inputs"),
        ("measure=samples&group_by=instrument", "measure", "samples by instrument"),
        ("measure=samples&test_category=Thyroid", "measure", "samples by test category"),
        ("department=immunology&test_category=Thyroid", "test_category",
         "tests by department and test category"),
        ("instrument=LAB-01-HEM-01&group_by=test_category", "test_category", "by instrument and"),
        ("instrument=LAB-01-HEM-01&department=immunology", "instrument", "not in this department"),
        ("instrument=LAB-01-HEM-01&laboratory=LAB-02", "instrument", "not in this laboratory"),
    ],
)  # fmt: skip
def test_impossible_questions(client: TestClient, query: str, field: str, message: str) -> None:
    response = client.get(f"{URL}?{query}")
    assert response.status_code == 422
    (detail,) = response.json()["error"]["details"]
    assert detail["field"] == f"query.{field}"
    assert message in detail["message"]


def test_an_instrument_without_any_work_has_no_forecast(client: TestClient, engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO instruments (code, laboratory_id, department_id)
                    VALUES ('LAB-01-HEM-99', 1, 1)""")
        )
    (series,) = get(client, instrument="LAB-01-HEM-99")["series"]
    assert series == {
        "group": None, "status": "insufficient_history", "history_days": 0, "accuracy": None,
        "past": [], "forecast": [],
    }  # fmt: skip


@pytest.mark.usefixtures("answers")
def test_a_new_instrument_waits_until_it_has_enough_history(
    client: TestClient, engine: Engine
) -> None:
    """All tests of one instrument in the last month move to a new one."""
    with engine.begin() as connection:
        connection.execute(
            text("""UPDATE test_results SET instrument_id =
                      (SELECT id FROM instruments WHERE code = 'LAB-01-HEM-99')
                    WHERE arrived_at >= '2026-02-20' AND instrument_id =
                      (SELECT id FROM instruments WHERE code = 'LAB-01-HEM-01')""")
        )
    summary = run_forecast(engine, CONFIG)
    assert (summary.series, summary.too_short) == (80, 1)
    assert "too little history for a forecast: 1" in command.describe(summary)
    (new,) = get(client, instrument="LAB-01-HEM-99")["series"]
    assert (new["status"], new["history_days"]) == ("insufficient_history", 30)
    (old,) = get(client, instrument="LAB-01-HEM-01")["series"]
    assert old["status"] == "ready"
    assert old["past"][-1]["actual"] == 0  # a day without work is zero, not unknown
    assert old["forecast"][0]["predicted"] < old["past"][0]["predicted"] / 3


@pytest.mark.usefixtures("answers")
def test_a_day_counts_once_its_last_hour_began(
    ingestion_db: IngestionDatabase, engine: Engine
) -> None:
    last = START + timedelta(days=DAYS - 1)
    begin = datetime(last.year, last.month, last.day, tzinfo=UTC)
    owner = create_engine(ingestion_db.owner_url)
    with owner.connect() as connection:  # never committed
        assert last_complete_day(connection) == last
        assert last_complete_day(connection, since=begin) == last
        assert last_complete_day(connection, since=begin + timedelta(days=1)) is None
        connection.execute(
            text("""DELETE FROM test_results
                    WHERE greatest(arrived_at, started_at, completed_at) >= :late"""),
            {"late": begin + timedelta(hours=23)},
        )
        assert last_complete_day(connection) == last - timedelta(days=1)
    owner.dispose()
    with engine.connect() as connection:
        # A period without data is a period of zeros.
        empty = load(connection, last + timedelta(days=2), last + timedelta(days=3))
    assert {s: counts.tolist() for s, counts in empty.counts.items()} == {
        Series(measure): [0, 0] for measure in Measure
    }


@pytest.mark.usefixtures("answers")
def test_two_forecasts_cannot_run_at_once(engine: Engine) -> None:
    with engine.connect() as other:
        other.execute(select(func.pg_advisory_lock(FORECAST_LOCK)))
        with pytest.raises(ForecastBusyError):
            run_forecast(engine, CONFIG)
        other.execute(select(func.pg_advisory_unlock(FORECAST_LOCK)))


@pytest.mark.usefixtures("answers")
def test_the_command_line(
    ingestion_db: IngestionDatabase, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:  # fmt: skip
    monkeypatch.setenv("LABFLOW_DATABASE_URL", ingestion_db.api_url)
    assert command.main([]) == 0
    assert command.main([]) == 0
    output = capsys.readouterr().out
    assert "forecasts for the 7 days after 2026-03-21" in output
    assert "nothing new was stored" in output
    assert "laboratory department (samples)" in output
    assert version_of(CONFIG) in output
    assert "warning" not in output
    assert command.main(["--config", str(tmp_path / "missing.toml")]) == 1
    (tmp_path / "bad.toml").write_text("coverage = 2")
    assert command.main(["--config", str(tmp_path / "bad.toml")]) == 1
    monkeypatch.setenv("LABFLOW_DATABASE_URL", "postgresql+psycopg://x:secret@127.0.0.1:1/x")
    assert command.main([]) == 1
    errors = capsys.readouterr().err
    assert errors.count("error: ") == 3
    assert "secret" not in errors


def test_too_little_data(ingestion_db: IngestionDatabase, engine: Engine, days: list[Path]) -> None:
    """Last in this file, because it empties the database."""
    ingestion_db.clear()
    summary = run_forecast(engine, CONFIG)
    assert summary.trained_to is None
    assert "nothing to forecast" in command.describe(summary)
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(ForecastRun)) == 0

    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    # Two files are missing.
    list(ingest(engine, [days[0], *days[3:20]]))
    summary = run_forecast(engine, CONFIG)
    assert summary.series == summary.too_short > 0
    assert summary.empty_days == 2
    described = command.describe(summary)
    assert "warning: days without any records, which count as zero: 2" in described
    assert "WAPE" not in described
    with client_of(ingestion_db) as client:
        (series,) = get(client)["series"]
        assert (series["status"], series["history_days"]) == ("insufficient_history", 20)
        assert get(client, "/evaluation")["levels"] == []
