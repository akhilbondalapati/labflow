"""The metrics, compared with a second calculation that uses neither the database nor the API.

The expected numbers come from the text of the simulated source file and the answer key, in plain
Python. Agreement therefore checks ingestion, the queries and the endpoints together.
"""

import csv
import statistics
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest
from app.main import create_app
from tests.conftest import IngestionDatabase, make_settings, simulate

pytestmark = pytest.mark.integration

API = "/api/v1/analytics"
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Row:
    sample: str
    laboratory: str
    department: str
    instrument: str
    category: str
    status: str
    arrived: datetime
    started: datetime | None
    ended: datetime | None


@dataclass(frozen=True)
class World:
    client: TestClient
    rows: list[Row]
    rejected: list[Any]  # laboratory, department, instrument, occurred_at, reason


@pytest.fixture(scope="module")
def world(
    ingestion_db: IngestionDatabase, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[World]:
    out = simulate(
        tmp_path_factory.mktemp("world") / "data",
        "--format", "csv", "--days", "20", "--laboratories", "2", "--seed", "5",
    )  # fmt: skip
    ingestion_db.clear()
    engine = create_engine(ingestion_db.api_url)
    with engine.begin() as connection:
        store_catalog(connection, read_catalog(DEFAULT_CATALOG))
    list(ingest(engine, [out / "source"]))
    with engine.connect() as connection:
        rejected = list(
            connection.execute(
                text("""SELECT l.code AS laboratory, d.name AS department, i.code AS instrument,
                               occurred_at, reason
                        FROM rejected_records r LEFT JOIN laboratories l ON l.id = r.laboratory_id
                        LEFT JOIN departments d ON d.id = r.department_id
                        LEFT JOIN instruments i ON i.id = r.instrument_id""")
            )
        )
    engine.dispose()
    with TestClient(create_app(make_settings(ingestion_db.api_url))) as client:
        yield World(client, accepted_rows(out), rejected)


def accepted_rows(out: Path) -> list[Row]:
    with (out / "ground_truth" / "record_labels.csv").open() as file:
        refused = {
            int(label["line"])
            for label in csv.DictReader(file)
            if label["expected_outcome"] != "accept"
        }

    def moment(value: str) -> datetime | None:
        # Some rows use another time zone, and days are UTC days.
        return datetime.fromisoformat(value).astimezone(UTC) if value else None

    rows = []
    with (out / "source" / "records.csv").open() as file:
        for line, r in enumerate(csv.DictReader(file), 2):
            if line in refused:
                continue
            rows.append(Row(
                r["sample_id"], r["laboratory_id"], r["department"], r["instrument_id"],
                r["test_category"], r["processing_status"],
                datetime.fromisoformat(r["arrived_at"]).astimezone(UTC), moment(r["started_at"]),
                moment(r["completed_at"]),
            ))  # fmt: skip
    return rows


def minutes(values: Sequence[timedelta]) -> dict[str, float | None]:
    if not values:
        return {"mean": None, "median": None, "p95": None}
    numbers = sorted(v.total_seconds() / 60 for v in values)
    # PostgreSQL's percentile_cont interpolates between the two nearest values.
    position = 0.95 * (len(numbers) - 1)
    low = int(position)
    high = min(low + 1, len(numbers) - 1)
    p95 = numbers[low] + (numbers[high] - numbers[low]) * (position - low)
    return {"mean": statistics.fmean(numbers), "median": statistics.median(numbers), "p95": p95}


def near(expected: Any) -> Any:
    if isinstance(expected, dict):
        return {k: near(v) for k, v in expected.items()}
    return pytest.approx(expected, abs=0.006) if isinstance(expected, float) else expected


def busy(rows: Sequence[Row], since: datetime, until: datetime) -> float:
    """Minutes with at least one run, found by walking through starts and ends in order."""
    events = []
    for r in rows:
        if r.started and r.ended and r.ended > since and r.started < until:
            events += [(max(r.started, since), 1), (min(r.ended, until), -1)]
    total, running, previous = timedelta(), 0, since
    for moment, change in sorted(events):
        if running:
            total += moment - previous
        running, previous = running + change, moment
    return total.total_seconds() / 60


QUERIES: dict[str, dict[str, str]] = {
    "everything": {"start_date": "2026-01-01", "end_date": "2026-01-20"},
    "one day": {"start_date": "2026-01-08", "end_date": "2026-01-08"},
    "laboratory": {"laboratory": "LAB-02", "start_date": "2026-01-05", "end_date": "2026-01-11"},
    "department": {"department": "immunology", "start_date": "2026-01-05",
                   "end_date": "2026-01-11"},
    "instrument": {"instrument": "LAB-01-MOL-02", "start_date": "2026-01-05",
                   "end_date": "2026-01-11"},
    "category": {"test_category": "Electrolytes", "start_date": "2026-01-05",
                 "end_date": "2026-01-11"},
    "all filters": {"laboratory": "LAB-01", "department": "clinical chemistry",
                    "instrument": "LAB-01-CHE-01", "test_category": "Metabolic",
                    "start_date": "2026-01-03", "end_date": "2026-01-15"},
    "contradictory": {"laboratory": "LAB-02", "instrument": "LAB-01-MOL-02",
                      "start_date": "2026-01-05", "end_date": "2026-01-11"},
    "before the data": {"start_date": "2025-12-01", "end_date": "2025-12-05"},
}  # fmt: skip


@dataclass(frozen=True)
class Case:
    query: dict[str, str]
    since: datetime
    until: datetime
    rows: list[Row]  # every accepted row that matches the filters, at any time

    def get(self, world: World, path: str, **more: Any) -> Any:
        response = world.client.get(f"{API}/{path}", params=self.query | more)
        assert response.status_code == 200, response.text
        return response.json()

    def during(self, moment: datetime | None) -> bool:
        return moment is not None and self.since <= moment < self.until

    @property
    def completed(self) -> list[Row]:
        return [r for r in self.rows if r.status == "completed" and self.during(r.ended)]

    @property
    def failed(self) -> list[Row]:
        return [r for r in self.rows if r.status == "failed" and self.during(r.ended)]


@pytest.fixture(params=QUERIES)
def case(request: pytest.FixtureRequest, world: World) -> Case:
    query = QUERIES[request.param]
    names = {"laboratory": "laboratory", "department": "department", "instrument": "instrument",
             "test_category": "category"}  # fmt: skip
    rows = [
        r
        for r in world.rows
        if all(getattr(r, name) == query[key] for key, name in names.items() if key in query)
    ]
    since = datetime.fromisoformat(query["start_date"]).replace(tzinfo=UTC)
    until = datetime.fromisoformat(query["end_date"]).replace(tzinfo=UTC) + DAY
    return Case(query, since, until, rows)


def open_at(rows: Sequence[Row], moment: datetime) -> list[Row]:
    return [r for r in rows if r.arrived < moment and (r.ended is None or r.ended >= moment)]


def rejected_rows(world: World, case: Case) -> list[Any]:
    return [
        r
        for r in world.rejected
        if case.during(r.occurred_at)
        and all(getattr(r, k) == case.query[k] for k in ("laboratory", "department", "instrument")
                if k in case.query)
    ]  # fmt: skip


def instruments(case: Case) -> list[str]:
    codes = {"hematology": "HEM", "clinical chemistry": "CHE", "immunology": "IMM",
             "molecular diagnostics": "MOL"}  # fmt: skip
    category_department = {"Electrolytes": "clinical chemistry", "Metabolic": "clinical chemistry"}
    category = case.query.get("test_category")
    return [
        code
        for lab in ("LAB-01", "LAB-02", "LAB-03")
        for department, short in codes.items()
        for code in (f"{lab}-{short}-01", f"{lab}-{short}-02")
        if case.query.get("laboratory", lab) == lab
        and case.query.get("department", department) == department
        and case.query.get("instrument", code) == code
        and (category is None or category_department[category] == department)
    ]


def test_overview(world: World, case: Case) -> None:
    days = (case.until - case.since).days
    arrived = [r for r in case.rows if case.during(r.arrived)]
    completed, failed = case.completed, case.failed
    backlog = open_at(case.rows, case.until)
    running = [r for r in backlog if r.started and r.started < case.until]
    has_instrument, has_category = "instrument" in case.query, "test_category" in case.query
    total_busy = sum(
        busy([r for r in case.rows if r.instrument == code], case.since, case.until)
        for code in instruments(case)
    )
    rejected = len(rejected_rows(world, case))
    judged = len(arrived) + rejected
    assert case.get(world, "overview") == near({
        "period": {k: case.query[k] for k in ("start_date", "end_date")},
        "arrived": len(arrived),
        "completed": len(completed),
        "failed": len(failed),
        "samples_processed": len({r.sample for r in completed + failed}),
        "completed_per_hour": len(completed) / days / 24,
        "turnaround_minutes": minutes([r.ended - r.arrived for r in completed if r.ended]),
        "backlog": {
            "as_of": case.until.isoformat().replace("+00:00", "Z"),
            "waiting": None if has_instrument else len(backlog) - len(running),
            "running": len(running),
        },
        "utilization": (
            total_busy / len(instruments(case)) / days / 1440 if instruments(case) else None
        ),
        "rejected": None if has_category else rejected,
        "acceptance_rate": None if has_category or not judged else len(arrived) / judged,
    })  # fmt: skip


@pytest.mark.parametrize("interval", ["hour", "day"])
@pytest.mark.parametrize("group_by", [None, "laboratory", "department", "instrument"])
def test_throughput(world: World, case: Case, interval: str, group_by: str | None) -> None:
    step = timedelta(hours=1) if interval == "hour" else DAY
    if group_by == "instrument" and interval == "hour":
        case = Case(case.query | {"end_date": case.query["start_date"]}, case.since,
                    case.since + DAY, case.rows)  # fmt: skip
    more = {"interval": interval} | ({"group_by": group_by} if group_by else {})
    answer = case.get(world, "throughput", **more)

    groups = [s["group"] for s in answer["series"]]
    if group_by == "instrument":
        assert groups == instruments(case)
    elif group_by == "laboratory":
        # LAB-03 is in the catalog but not in the data. It must be there, with zeros.
        only = case.query.get("laboratory")
        assert groups == ([only] if only else ["LAB-01", "LAB-02", "LAB-03"])
    with_backlog = group_by != "instrument" and "instrument" not in case.query
    for series in answer["series"]:
        rows = case.rows
        if group_by:
            rows = [r for r in rows if getattr(r, group_by) == series["group"]]

        def bucket(moment: datetime) -> int:
            return (moment - case.since) // step

        arrived = Counter(bucket(r.arrived) for r in rows if case.during(r.arrived))
        ended = Counter(
            (r.status, bucket(r.ended)) for r in rows if r.ended and case.during(r.ended)
        )
        expected = [
            {
                "start": (case.since + n * step).isoformat().replace("+00:00", "Z"),
                "arrived": arrived[n],
                "completed": ended["completed", n],
                "failed": ended["failed", n],
                "backlog": (
                    len(open_at(rows, case.since + (n + 1) * step)) if with_backlog else None
                ),
            }
            for n in range((case.until - case.since) // step)
        ]
        assert series["points"] == expected


@pytest.mark.parametrize("group_by", ["laboratory", "department", "instrument"])
def test_turnaround_times(world: World, case: Case, group_by: str) -> None:
    def describe(name: str | None, rows: Sequence[Row]) -> dict[str, Any]:
        done = [(r.arrived, r.started, r.ended) for r in rows if r.started and r.ended]
        return {
            "group": name,
            "tests": len(done),
            "turnaround_minutes": minutes([end - arrival for arrival, _, end in done]),
            "waiting_minutes": minutes([start - arrival for arrival, start, _ in done]),
            "processing_minutes": minutes([end - start for _, start, end in done]),
        }

    answer = case.get(world, "turnaround-times", group_by=group_by)
    completed = case.completed
    assert answer["overall"] == near(describe(None, completed))
    assert {getattr(r, group_by) for r in completed} <= {g["group"] for g in answer["groups"]}
    for group in answer["groups"]:
        members = [r for r in completed if getattr(r, group_by) == group["group"]]
        assert group == near(describe(group["group"], members))
    times = [(r.ended - r.arrived).total_seconds() / 60 for r in completed if r.ended]
    for bin_ in answer["histogram"]:
        high = float("inf") if bin_["to_minutes"] is None else bin_["to_minutes"]
        assert bin_["tests"] == sum(bin_["from_minutes"] <= t < high for t in times)
    assert sum(b["tests"] for b in answer["histogram"]) == len(completed)


def test_utilization(world: World, case: Case) -> None:
    answer = case.get(world, "utilization")
    assert [item["instrument"] for item in answer["items"]] == instruments(case)
    length = (case.until - case.since) / timedelta(minutes=1)
    for item in answer["items"]:
        mine = [r for r in case.rows if r.instrument == item["instrument"]]
        time = busy(mine, case.since, case.until)
        completed = sum(r.instrument == item["instrument"] for r in case.completed)
        failed = sum(r.instrument == item["instrument"] for r in case.failed)
        ended = completed + failed
        assert item["busy_minutes"] == pytest.approx(time, abs=0.051)
        assert item["utilization"] == pytest.approx(time / length, abs=0.0001)
        assert (item["completed"], item["failed"]) == (completed, failed)
        assert item["error_rate"] == (pytest.approx(failed / ended, abs=0.0001) if ended else None)


def test_data_quality(world: World, case: Case) -> None:
    if "test_category" in case.query:
        response = world.client.get(f"{API}/data-quality", params=case.query)
        assert response.status_code == 422  # A damaged row may not say which test it was for.
        return
    answer = case.get(world, "data-quality")
    arrived = Counter(r.arrived.date() for r in case.rows if case.during(r.arrived))
    rejected = rejected_rows(world, case)
    by_day = Counter(r.occurred_at.date() for r in rejected)
    days = [case.since.date() + n * DAY for n in range((case.until - case.since).days)]
    assert answer["daily"] == [
        {"day": d.isoformat(), "accepted": arrived[d], "rejected": by_day[d]} for d in days
    ]
    assert (answer["accepted"], answer["rejected"]) == (arrived.total(), len(rejected))
    reasons = {r["reason"]: r["rejected"] for r in answer["reasons"]}
    assert reasons == Counter(r.reason for r in rejected)


def test_the_comparison_is_not_empty(world: World) -> None:
    """Guards the tests above against agreeing about nothing."""
    assert len(world.rows) > 10_000
    assert len({r.status for r in world.rows}) >= 2
    assert sum(r.instrument is not None for r in world.rejected) > 100
    midnight = datetime(2026, 1, 9, tzinfo=UTC)
    assert open_at(world.rows, midnight + timedelta(hours=11))
    run = [r for r in world.rows if r.started and r.ended and r.started < midnight < r.ended]
    assert run  # At least one run is cut by the edge of the "one day" period.
    counts = Counter((r.instrument, r.started) for r in world.rows if r.started)
    assert max(counts.values()) > 1  # Instruments do run several tests at once.


def test_the_default_period_is_the_last_30_days_of_data(world: World) -> None:
    last = max(r.arrived for r in world.rows).date()
    answer = world.client.get(f"{API}/overview").json()
    assert answer["period"] == {
        "start_date": (last - 29 * DAY).isoformat(),
        "end_date": last.isoformat(),
    }
    data = world.client.get(f"{API}/filters").json()
    assert data["data"] == {
        "start_date": min(r.arrived for r in world.rows).date().isoformat(),
        "end_date": last.isoformat(),
    }
    assert date.fromisoformat(data["data"]["start_date"]) == date(2026, 1, 1)
    assert data["laboratories"] == ["LAB-01", "LAB-02", "LAB-03"]
    categories = {c["name"]: c["departments"] for c in data["test_categories"]}
    assert list(categories) == sorted(categories)
    assert categories["Electrolytes"] == ["clinical chemistry"]
    assert {d for departments in categories.values() for d in departments} == set(
        data["departments"]
    )
