"""Reads the saved benchmark results, for the API and for the charts in the documentation.

The files are written by the programs in the folder `benchmarks`. They contain more than what is
read here.
"""

import json
import logging
import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.schemas.performance import (
    ApiBenchmark,
    Benchmarks,
    Comparison,
    DetectionBenchmark,
    DetectionMethod,
    EndpointTimes,
    ForecastBenchmark,
    ForecastMethod,
    ForecastScenario,
    Goal,
    IndexBenchmark,
    IndexedQuery,
    IngestionBenchmark,
    IngestionMeasurement,
    LoadScenario,
    MeasuredOn,
    Way,
)

logger = logging.getLogger("labflow.benchmarks")

# The targets of the specification, section 11.
TARGET_RECORDS = 100_000
TARGET_RECORDS_PER_SECOND = 1_000
TARGET_F1 = 0.90
TARGET_MAPE = 0.15

# The scenario that was chosen for judging the response time before anything was optimized.
JUDGED = "month, 10 clients"
NO_WORK = "no work (/health)"

DETECTION_METHODS = {
    "as_shipped": "LabFlow",
    "statistical": "LabFlow, thresholds chosen like the others",
    "isolation_forest_on_detectors": "Isolation Forest on LabFlow's scores",
    "isolation_forest_per_category": "Isolation Forest per category",
    "isolation_forest": "One Isolation Forest",
    "z_score": "Z-score",
    "iqr": "Interquartile range",
    "ewma": "Moving average (EWMA)",
    "mad": "Median absolute deviation",
}
FORECAST_METHODS = {
    "weekday_smoothing": "Weekday smoothing",
    "holt_winters": "Holt-Winters",
    "sarima": "SARIMA",
    "gradient_boosting": "Gradient boosting",
    "weekday_mean_all_weeks": "Weekday mean, all weeks",
    "weekday_mean_8_weeks": "Weekday mean, 8 weeks",
    "weekday_mean_4_weeks": "Weekday mean, 4 weeks",
    "seasonal_naive": "Repeating last week",
    "historical_mean": "Historical mean",
    "naive": "Repeating yesterday",
}
FORECAST_SCENARIOS = {
    "as_simulated": "Ordinary demand",
    "demand_drops_30_percent": "Demand drops by 30%",
}

# From the slowest to the fastest, as they are shown.
MEMORY = {
    "file cache empty too": "Nothing in memory",
    "PostgreSQL's memory empty": "In the file cache",
    "again": "In PostgreSQL's memory",
}

Raw = dict[str, Any]


def _measured_on(raw: Raw) -> MeasuredOn:
    environment = dict(raw["environment"])
    # Docker reports bytes.
    environment["docker"] = re.sub(
        r"(\d+) bytes", lambda size: f"{int(size[1]) / 2**30:.1f} GB", environment["docker"]
    )
    return MeasuredOn(date=raw["date"], **environment)


def _ingestion(raw: Raw) -> IngestionBenchmark:
    def group(kind: str, name: Callable[[str, Raw], str]) -> list[IngestionMeasurement]:
        return [
            IngestionMeasurement(
                name=name(label.removeprefix(f"{kind}: "), e),
                records=e["records"],
                seconds=e["seconds"],
                records_per_second=e["median_records_per_second"],
                slowest=e["slowest_records_per_second"],
                fastest=e["fastest_records_per_second"],
                python_cpu_seconds=e["python_cpu_seconds"],
                database_cpu_seconds=e.get("database_cpu_seconds"),
                peak_memory_mb=e["peak_memory_mb"],
                stored_mb=round(sum(e["database_mb"].values()), 1),
            )
            for label, e in raw["results"].items()
            if label.startswith(f"{kind}: ")
        ]

    return IngestionBenchmark(
        measured_on=_measured_on(raw),
        file_sizes=group("records", lambda _, e: f"{e['records']:,} records"),
        ways_of_writing=group("method", lambda name, _: name[0].upper() + name[1:]),
        batch_sizes=group("batch size", lambda name, _: f"{int(name):,} rows"),
    )


def _comparisons(raw: Raw) -> list[Comparison]:
    return [
        Comparison(
            question=question,
            ways=[Way(name=name, **_times(entry)) for name, entry in ways.items()],
        )
        for question, ways in raw.items()
    ]


def _times(entry: Raw) -> Raw:
    return {name: entry[name] for name in ("median_ms", "min_ms", "max_ms")}


def _api(raw: Raw) -> ApiBenchmark:
    return ApiBenchmark(
        measured_on=_measured_on(raw),
        test_results=raw["test_results_rows"],
        target_p95_ms=raw["target_p95_ms"],
        scenarios=[
            LoadScenario(
                name=name,
                days=scenario["days"],
                clients=scenario["clients"],
                requests_per_second=scenario["requests_per_second"],
                endpoints=sorted(
                    (
                        EndpointTimes(name=kind, **{f: e[f] for f in EndpointTimes.model_fields
                                                    if f != "name"})
                        for kind, e in scenario["kinds"].items()
                        if kind != NO_WORK
                    ),
                    key=lambda endpoint: -endpoint.p95_ms,
                ),
            )
            for name, scenario in raw["scenarios"].items()
        ],
        first_answers=_comparisons(
            {
                question: {name: ways[state] for state, name in MEMORY.items()}
                for question, ways in raw["first_answers"].items()
            }
        ),
        daily_totals=_comparisons(raw["explain_analyze"]),
    )  # fmt: skip


def _indexes(raw: Raw) -> IndexBenchmark:
    queries = []
    for name, ways in raw["queries"].items():
        if "none" not in ways:
            continue  # a comparison of two schemas, not of indexes
        used = ways.get(raw["in_the_schema"].get(name))
        queries.append(
            IndexedQuery(
                name=name,
                without_index_ms=ways["none"]["median_ms"],
                index=used and used["index"],
                with_index_ms=used and used["median_ms"],
                index_mb=used and used["size_mb"],
            )
        )
    return IndexBenchmark(
        measured_on=_measured_on(raw), test_results=raw["test_results_rows"], queries=queries
    )


def _detection(raw: Raw) -> DetectionBenchmark:
    methods = []
    for key, method in raw["methods"].items():
        found = method["at_least_10_records"]
        methods.append(
            DetectionMethod(
                name=DETECTION_METHODS[key],
                in_use=key == "as_shipped",
                precision=found["precision"],
                recall=found["recall"],
                f1=found["f1"],
                f1_low=found["f1_interval"][0],
                f1_high=found["f1_interval"][1],
            )
        )
    return DetectionBenchmark(
        date=raw["date"],
        datasets=len(raw["seeds"]),
        target_f1=TARGET_F1,
        methods=sorted(methods, key=lambda method: (not method.in_use, -method.f1)),
    )


def _forecasts(raw: Raw) -> ForecastBenchmark:
    shipped = raw["as_shipped"].split()[0]
    return ForecastBenchmark(
        date=raw["date"],
        datasets=len(raw["seeds"]),
        target_mape=TARGET_MAPE,
        scenarios=[
            ForecastScenario(
                name=FORECAST_SCENARIOS[key],
                methods=sorted(
                    (
                        ForecastMethod(
                            name=name,
                            in_use=method == shipped,
                            mape=scenario["methods"][method]["target_mape"],
                            mape_low=scenario["methods"][method]["target_mape_interval"][0],
                            mape_high=scenario["methods"][method]["target_mape_interval"][1],
                            relative_error=scenario["methods"][method]["relative_error"],
                        )
                        # The limit is not a method. It knows what the simulator had planned.
                        for method, name in FORECAST_METHODS.items()
                    ),
                    key=lambda method: (not method.in_use, method.mape),
                ),
            )
            for key, scenario in raw["scenarios"].items()
        ],
    )


def _goals(found: Benchmarks) -> Iterable[Goal]:
    def goal(name: Any, target: float, measured: float, more_is_better: bool = True) -> Goal:
        met = measured >= target if more_is_better else measured < target
        return Goal(
            name=name, target=target, measured=measured, more_is_better=more_is_better, met=met
        )

    if found.ingestion:
        largest = max(found.ingestion.file_sizes, key=lambda size: size.records)
        yield goal("records_ingested", TARGET_RECORDS, largest.records)
        yield goal("ingestion_speed", TARGET_RECORDS_PER_SECOND, largest.records_per_second)
    if found.api:
        judged = next(s for s in found.api.scenarios if s.name == JUDGED)
        slowest = judged.endpoints[0]
        yield goal("response_time", found.api.target_p95_ms, slowest.p95_ms, more_is_better=False)
    if found.detection:
        yield goal("anomaly_f1", TARGET_F1, found.detection.methods[0].f1)
    if found.forecasts:
        ordinary = found.forecasts.scenarios[0].methods[0]
        yield goal("forecast_mape", TARGET_MAPE, ordinary.mape, more_is_better=False)


def _read[T: BaseModel](folder: Path, name: str, parse: Callable[[Raw], T]) -> T | None:
    try:
        return parse(json.loads((folder / name).read_text()))
    except FileNotFoundError:
        return None  # never measured
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        # An old or damaged file must not take the other results with it.
        logger.warning(
            "unreadable benchmark results",
            extra={"fields": {"file": name, "error": type(error).__name__}},
        )
        return None


def read_benchmarks(folder: Path) -> Benchmarks:
    found = Benchmarks(
        goals=[],
        ingestion=_read(folder, "ingestion_benchmark.json", _ingestion),
        api=_read(folder, "api_benchmark.json", _api),
        indexes=_read(folder, "index_benchmark.json", _indexes),
        detection=_read(folder, "anomaly_evaluation.json", _detection),
        forecasts=_read(folder, "forecast_evaluation.json", _forecasts),
    )
    return found.model_copy(update={"goals": list(_goals(found))})
