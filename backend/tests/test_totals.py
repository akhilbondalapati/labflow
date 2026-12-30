"""The totals per day always agree with the results, however those are changed.

The expected totals are calculated from the stored results in plain Python.
"""

import random
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine, insert, text

from app.forecasting.history import Level, load
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.main import create_app
from app.migrate import MigrationSettings, alembic_config, migrate
from app.models import IngestionRun, Measure, Sample, TestResult
from tests.conftest import IngestionDatabase, make_settings

pytestmark = pytest.mark.integration

T0 = datetime(2026, 3, 1, tzinfo=UTC)
DAY, MINUTE = timedelta(days=1), timedelta(minutes=1)
ENDED = ("completed", "failed")


@pytest.fixture
def owner(ingestion_db: IngestionDatabase) -> Iterator[Engine]:
    """The tables' owner, who may delete. The API's role may not."""
    ingestion_db.clear()
    engine = create_engine(ingestion_db.owner_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
        connection.execute(
            insert(IngestionRun).values(
                source_name="x", source_format="csv", source_sha256="0" * 64
            )
        )
        connection.execute(
            text("""INSERT INTO reagent_batches (code, laboratory_id, department_id)
                    SELECT 'RB-' || id, laboratory_id, department_id FROM instruments""")
        )
    yield engine
    engine.dispose()


def expected(connection: Connection) -> tuple[dict[Any, tuple[int, ...]], dict[Any, float]]:
    """What the two tables should contain, apart from rows that only have zeros."""
    counts: Counter[tuple[Any, str]] = Counter()
    runs: dict[tuple[date, int], list[tuple[datetime, datetime]]] = defaultdict(list)
    for r in connection.execute(TestResult.__table__.select()):
        place = (r.laboratory_id, r.department_id, r.test_definition_id, r.instrument_id)
        counts[(r.arrived_at.astimezone(UTC).date(), *place), "arrived"] += 1
        if r.completed_at is None:
            continue
        start, end = r.started_at.astimezone(UTC), r.completed_at.astimezone(UTC)
        counts[(end.date(), *place), r.status] += 1
        while start < end:
            midnight = datetime(start.year, start.month, start.day, tzinfo=UTC) + DAY
            runs[start.date(), r.instrument_id].append((start, min(end, midnight)))
            start = midnight
    busy = {}
    for key, found in runs.items():
        total, until = timedelta(), datetime.min.replace(tzinfo=UTC)
        for start, end in sorted(found):
            total += max(end - max(start, until), timedelta())
            until = max(until, end)
        busy[key] = total.total_seconds()
    keys = {key for key, _ in counts}
    return {k: tuple(counts[k, n] for n in ("arrived", *ENDED)) for k in keys}, busy


def stored(connection: Connection) -> tuple[dict[Any, tuple[int, ...]], dict[Any, float]]:
    counts = {
        tuple(row[:5]): tuple(row[5:])
        for row in connection.execute(
            text("""SELECT day, laboratory_id, department_id, test_definition_id, instrument_id,
                           arrived, completed, failed FROM daily_tests
                    WHERE (arrived, completed, failed) <> (0, 0, 0)""")
        )
    }
    busy = connection.execute(
        text("SELECT day, instrument_id, busy_seconds FROM instrument_days WHERE busy_seconds > 0")
    )
    return counts, {(day, instrument): seconds for day, instrument, seconds in busy}


def assert_agreement(connection: Connection) -> None:
    (counts, busy), (found_counts, found_busy) = expected(connection), stored(connection)
    assert found_counts == counts
    assert found_busy == pytest.approx(busy, abs=1e-5)


class Hospital:
    """Adds, changes and removes results at random, several per statement."""

    def __init__(self, connection: Connection, seed: int) -> None:
        self.connection = connection
        self.chance = random.Random(seed)  # noqa: S311
        self.number = 0
        self.places = connection.execute(
            text("""SELECT i.id AS instrument, i.laboratory_id, i.department_id, b.id AS batch,
                           t.id AS test
                    FROM instruments i JOIN reagent_batches b ON b.code = 'RB-' || i.id
                    JOIN test_definitions t ON t.department_id = i.department_id
                    ORDER BY i.id, t.id LIMIT 12""")  # two instruments, so that runs overlap
        ).all()

    def progress(self, arrived: datetime, status: str) -> dict[str, Any]:
        """The fields that a test of this status has."""
        unknown = "instrument_id reagent_batch_id started_at instrument_status completed_at value"
        empty = dict.fromkeys([*unknown.split(), "qc_status"])
        if status == "queued":
            return empty
        started = arrived + self.chance.random() * 300 * MINUTE
        fields = empty | {"started_at": started, "instrument_status": "ok"}
        if status in ENDED:
            # Up to a whole day, and sometimes exactly until midnight.
            midnight = datetime(started.year, started.month, started.day, tzinfo=UTC) + DAY
            length = self.chance.choice([5 * MINUTE, 40 * MINUTE, DAY, midnight - started])
            fields["completed_at"] = started + length
        if status == "completed":
            fields |= {"value": 1.0, "qc_status": "pass"}
        return fields

    def add(self, tests: int) -> None:
        samples, results = [], []
        for _ in range(tests):
            self.number += 1
            place = self.chance.choice(self.places)
            arrived = T0 + self.chance.random() * 4 * DAY
            status = self.chance.choice(["queued", "in_progress", "completed", "completed",
                                         "completed", "failed"])  # fmt: skip
            samples.append({"code": f"S{self.number}", "laboratory_id": place.laboratory_id,
                            "collected_at": arrived, "arrived_at": arrived})  # fmt: skip
            fields = self.progress(arrived, status)
            if status != "queued":
                fields |= {"instrument_id": place.instrument, "reagent_batch_id": place.batch}
            results.append({
                "source_record_id": f"R{self.number}", "ingestion_run_id": 1, "status": status,
                "arrived_at": arrived, "laboratory_id": place.laboratory_id,
                "department_id": place.department_id, "test_definition_id": place.test, **fields,
            })  # fmt: skip
        ids = self.connection.scalars(
            insert(Sample).returning(Sample.id, sort_by_parameter_order=True), samples
        )
        rows = [row | {"sample_id": sample} for row, sample in zip(results, ids, strict=True)]
        self.connection.execute(insert(TestResult).values(rows))  # one statement

    def finish_waiting(self) -> None:
        """What a later file does: waiting tests get an instrument and a result."""
        self.connection.execute(
            text("""UPDATE test_results r SET status = 'completed', instrument_id = i.id,
                        reagent_batch_id = b.id, instrument_status = 'ok', value = 1,
                        qc_status = 'pass', started_at = arrived_at + interval '20 hours',
                        completed_at = arrived_at + interval '29 hours'
                    FROM instruments i, reagent_batches b
                    WHERE r.status = 'queued' AND r.id % 2 = :odd AND b.code = 'RB-' || i.id
                      AND i.id = (SELECT min(id) FROM instruments n
                                  WHERE (n.laboratory_id, n.department_id)
                                      = (r.laboratory_id, r.department_id))"""),
            {"odd": self.chance.randrange(2)},
        )

    def correct(self) -> None:
        """Move some runs, which can shorten the time in use as well."""
        self.connection.execute(
            text("""UPDATE test_results SET started_at = started_at + interval '3 hours',
                        completed_at = completed_at + interval '100.5 seconds' + interval '3 hours'
                    WHERE completed_at < started_at + interval '20 hours' AND id % 5 = :part"""),
            {"part": self.chance.randrange(5)},
        )

    def remove(self) -> None:
        self.connection.execute(
            text("DELETE FROM test_results WHERE id % 4 = :part"),
            {"part": self.chance.randrange(4)},
        )


@pytest.mark.parametrize("seed", range(4))
def test_totals_follow_every_change(owner: Engine, seed: int) -> None:
    with owner.begin() as connection:
        hospital = Hospital(connection, seed)
        hospital.add(60)
        assert_agreement(connection)
        for _ in range(12):
            match hospital.chance.randrange(5):
                case 0:
                    hospital.finish_waiting()
                case 1:
                    hospital.correct()
                case 2:
                    hospital.remove()
                case few_or_many:
                    hospital.add(1 if few_or_many == 3 else 30)
            assert_agreement(connection)
        counts, busy = stored(connection)
        assert len(counts) > 10
        assert len(busy) > 5

        connection.execute(text("UPDATE test_results SET value = value"))  # changes nothing
        assert stored(connection) == (counts, busy)
        connection.execute(text("DELETE FROM test_results WHERE id < 0"))  # not even one row
        assert stored(connection) == (counts, busy)
        connection.execute(text("TRUNCATE test_results"))
        assert stored(connection) == ({}, {})


def test_the_forecasts_count_every_test_once_per_level(owner: Engine) -> None:
    with owner.begin() as connection:
        Hospital(connection, seed=5).add(80)
        waiting = connection.scalar(
            text("SELECT count(*) FROM test_results WHERE status = 'queued'")
        )
        history = load(connection, T0.date(), T0.date() + 4 * DAY, (Measure.TESTS,))
    tests: Counter[Level] = Counter()
    for series, counts in history.counts.items():
        tests[series.level] += int(counts.sum())
    assert waiting
    # A waiting test has no instrument yet.
    assert tests == dict.fromkeys(Level, 80) | {Level.INSTRUMENT: 80 - waiting}


def test_the_migration_counts_what_is_stored_already(
    owner: Engine, ingestion_db: IngestionDatabase
) -> None:
    with owner.begin() as connection:
        hospital = Hospital(connection, seed=9)
        hospital.add(80)
        command.downgrade(alembic_config(connection), "0006")
        hospital.add(20)  # without triggers
    migrate(MigrationSettings.model_validate(
        {"migration_database_url": ingestion_db.owner_url, "database_url": ingestion_db.api_url}
    ))  # fmt: skip
    with owner.begin() as connection:
        assert len(expected(connection)[0]) > 20
        assert_agreement(connection)
        hospital.connection = connection
        hospital.add(20)
        assert_agreement(connection)


def test_percentiles_match_postgresql(owner: Engine, ingestion_db: IngestionDatabase) -> None:
    """They are calculated outside the database, here from times with fractions of a second."""
    with owner.begin() as connection:
        Hospital(connection, seed=3).add(150)
        rows = connection.execute(
            text("""SELECT d.name, count(*) AS tests, avg(x) / 60 AS mean,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY x) / 60 AS median,
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY x) / 60 AS p95
                    FROM test_results JOIN departments d ON d.id = department_id
                    CROSS JOIN LATERAL date_part('epoch', completed_at - arrived_at) AS x
                    WHERE status = 'completed' GROUP BY 1""")
        ).all()
    period = {"start_date": "2026-03-01", "end_date": "2026-03-31"}
    with TestClient(create_app(make_settings(ingestion_db.api_url))) as client:
        answer = client.get("/api/v1/analytics/turnaround-times", params=period).json()
    found = {g["group"]: g for g in answer["groups"] if g["tests"]}
    assert set(found) == {row.name for row in rows}
    for row in rows:
        assert found[row.name]["tests"] == row.tests > 20
        values = {"mean": row.mean, "median": row.median, "p95": row.p95}
        assert found[row.name]["turnaround_minutes"] == pytest.approx(values, abs=0.0051)


def test_changes_that_are_undone_leave_no_trace(owner: Engine) -> None:
    with owner.connect() as connection:
        Hospital(connection, seed=1).add(30)
        assert stored(connection)[0]
        connection.rollback()
        assert stored(connection) == ({}, {})
