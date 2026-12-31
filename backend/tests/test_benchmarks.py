"""The benchmarks: what they make of their measurements, and what they record about a run."""

from pathlib import Path

import charts
import environment
import pytest
from index_benchmark import CANDIDATES, chosen
from ingestion_benchmark import summary
from sqlalchemy import create_engine


def measured(seconds: float, database_cpu: float | None = 3.0) -> dict[str, object]:
    return {
        "records": 1_000, "seconds": seconds, "python_cpu_seconds": seconds / 2,
        "peak_memory_mb": seconds * 10, "database_cpu_seconds": database_cpu,
        "database_mb": {"test_results": 1.5},
    }  # fmt: skip


def test_repeated_runs_are_reported_with_their_spread_and_not_with_the_best_one() -> None:
    entry = summary([measured(5.0), measured(2.0), measured(4.0)])
    assert entry["seconds"] == [5.0, 2.0, 4.0]
    assert entry["median_seconds"] == 4.0
    assert entry["median_records_per_second"] == 250
    assert entry["slowest_records_per_second"] == 200
    assert entry["fastest_records_per_second"] == 500
    assert entry["python_cpu_seconds"] == 2.0
    assert entry["peak_memory_mb"] == 50
    assert entry["database_cpu_seconds"] == 3.0


def test_without_docker_the_processor_time_of_the_database_is_left_out() -> None:
    assert "database_cpu_seconds" not in summary([measured(1.0, None), measured(2.0)])
    assert environment.database_cpu_seconds("") is None


def test_the_index_of_the_schema_is_told_from_the_alternatives() -> None:
    found = {query: chosen(query, candidates) for query, candidates in CANDIDATES.items()}
    assert found["daily_workload"] == "times_brin"
    assert found["open_work"] == "open_partial"
    assert found["sample_detail"] == "sample"
    # Measured, but not worth an index.
    assert found["rejections_by_day"] is None
    assert found["yearly_workload"] is None


def test_a_missing_or_failing_program_leaves_nothing_behind() -> None:
    assert environment.output("labflow-has-no-such-program") == ""
    assert environment.output("git", "no-such-command") == ""


@pytest.mark.integration
def test_a_result_says_where_it_was_measured(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.connect() as connection:
        found = environment.describe(connection, "local", "defaults")
    engine.dispose()
    assert found["where"] == "local"
    assert found["postgresql"].startswith("18")
    assert found["cpu_cores"] >= 1
    assert found["memory_gb"] >= 1
    assert found["libraries"]["fastapi"]
    # Nothing about whose computer it was.
    assert set(found) == {
        "where", "cpu", "cpu_cores", "memory_gb", "operating_system", "docker", "postgresql",
        "python", "libraries", "settings", "commit", "power", "load_before",
    }  # fmt: skip


def test_the_charts_of_the_documentation_show_the_saved_results() -> None:
    """If this fails, run `make charts` after a benchmark."""
    assert {path.stem for path in charts.CHARTS.iterdir()} == set(charts.FIGURES)
    for name, (_, sources) in charts.FIGURES.items():
        assert charts.fingerprint(sources) in (charts.CHARTS / f"{name}.svg").read_text(), name


def test_the_same_results_always_give_the_same_charts(tmp_path: Path) -> None:
    for attempt in ("one", "two"):
        charts.draw(tmp_path / attempt)
    for name in charts.FIGURES:
        one, two = ((tmp_path / attempt / f"{name}.svg").read_text() for attempt in ("one", "two"))
        assert one == two
