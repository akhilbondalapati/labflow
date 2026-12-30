"""Compare forecasting methods on datasets that none of them was developed on, by fixed rules.

Run with `make benchmark-forecasts`. The rules are in docs/FORECASTING.md. Every dataset is
generated, ingested into a database of its own and counted by LabFlow, so the methods see exactly
what they would see in the application.
"""

import argparse
import json
import tempfile
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np
import sklearn
import statsmodels
from scipy.stats import poisson

from app.forecasting.backtest import Errors, compare, total, walk_forward
from app.forecasting.config import HORIZON, WEEK
from app.forecasting.history import Floats, Level, Series, load_all
from app.forecasting.model import weekday_smoothing
from app.forecasting.store import version_of
from app.models.analysis import Measure
from evaluation_datasets import WORKERS, ingested, template
from forecast_methods import BASELINE, CONFIG, SHIPPED, methods

RESERVED = tuple(range(201, 211))
FIRST_ORIGIN = 60
# Forecasts that start every eight days cover each day at most once, and in time each weekday is
# met at every distance.
STEP = HORIZON + 1
CHANGE_DAY = 100
REMAINING = 0.7
LIMIT = "limit"
SCENARIOS = ("as_simulated", "demand_drops_30_percent")
TARGET = (Measure.SAMPLES, Level.TOTAL)  # "overall daily sample volume" in the specification
CORES = 9

Key = tuple[Measure, Level]


@dataclass(frozen=True)
class Dataset:
    """Daily counts, one row per series, and the demand that the simulator had planned."""

    seed: int
    series: tuple[Series, ...]
    counts: Floats
    planned: Floats  # relative size of every day, from the simulator's parameters
    weekday: int  # of the first day, Monday is 0


@dataclass(frozen=True)
class Result:
    """What one method did on one dataset. Errors are kept by series level."""

    errors: dict[Key, Errors]
    by_day_ahead: tuple[Errors, ...]  # of TARGET only


def planned_demand(manifest: dict[str, Any], days: int) -> tuple[Floats, int]:
    """The simulator's formula without its noise: weekday times growth."""
    work = manifest["config"]["workload"]
    first = date.fromisoformat(manifest["config"]["start"]).weekday()
    day = np.arange(days)
    weekday = (day + first) % WEEK
    factor = np.select(
        [weekday == 5, weekday == 6], [work["saturday_factor"], work["sunday_factor"]], 1.0
    )
    return factor * (1 + work["annual_growth"]) ** (day / 365), first


def read_dataset(seed: int) -> Dataset:
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "data"
        with ingested(seed, out) as engine, engine.connect() as connection:
            history = load_all(connection)
        manifest = json.loads((out / "ground_truth" / "manifest.json").read_text())
    assert history is not None
    series = tuple(sorted(history.counts, key=repr))
    counts = np.array([history.counts[s] for s in series])
    planned, weekday = planned_demand(manifest, counts.shape[1])
    print(f"seed {seed}: {counts.shape[1]} days, {len(series)} series", flush=True)
    return Dataset(seed, series, counts, planned, weekday)


def after_change(dataset: Dataset) -> Floats:
    """The same data, but from one day on, each test only exists with a chance of 70%."""
    rng = np.random.default_rng(dataset.seed)
    later = rng.binomial(dataset.counts[:, CHANGE_DAY:].astype(np.int64), REMAINING)
    return np.concatenate([dataset.counts[:, :CHANGE_DAY], later], axis=1)


def origins_of(scenario: str, days: int) -> range:
    first = FIRST_ORIGIN if scenario == SCENARIOS[0] else CHANGE_DAY + HORIZON
    return range(first, days - HORIZON + 1, STEP)


def limit(dataset: Dataset, counts: Floats, scenario: str) -> Floats:
    """The forecast of someone who knows the planned demand of every day, and the average size of
    each series over the whole period. Only chance is left, which nobody can predict."""
    planned = dataset.planned.copy()
    if scenario != SCENARIOS[0]:
        planned[CHANGE_DAY:] *= REMAINING
    return np.asarray(np.outer(counts.sum(axis=1) / planned.sum(), planned))


def collect(series: Sequence[Series], found: Sequence[Errors]) -> dict[Key, Errors]:
    levels: dict[Key, Errors] = {}
    for s, errors in zip(series, found, strict=True):
        key = (s.measure, s.level)
        levels[key] = levels.get(key, Errors()) + errors
    return levels


def run_method(task: tuple[Dataset, str, str]) -> Result:
    dataset, scenario, name = task
    counts = dataset.counts if scenario == SCENARIOS[0] else after_change(dataset)
    known = limit(dataset, counts, scenario) if name == LIMIT else None
    predict = None if name == LIMIT else methods()[name]
    found = [Errors() for _ in dataset.series]
    ahead = [Errors() for _ in range(HORIZON)]
    target = dataset.series.index(Series(TARGET[0]))
    for origin in origins_of(scenario, counts.shape[1]):
        days = slice(origin, origin + HORIZON)
        predicted = known[:, days] if known is not None else predict(counts[:, :origin])  # type: ignore[misc]
        for i, actual in enumerate(counts[:, days]):
            before = counts[i, origin - WEEK : origin]
            none = (np.full(HORIZON, np.inf), np.full(HORIZON, -np.inf))
            found[i] += compare(actual, predicted[i], none, before)
            if i == target:
                for h in range(HORIZON):
                    one = slice(h, h + 1)
                    ahead[h] += compare(
                        actual[one], predicted[i, one], (none[0][one], none[1][one]), before[one]
                    )
    return Result(collect(dataset.series, found), tuple(ahead))


@dataclass(frozen=True)
class Coverage:
    """How often the actual count was inside an interval, and how wide it was."""

    days: int = 0
    inside: int = 0
    weekend_days: int = 0
    weekend_inside: int = 0
    width: float = 0
    volume: float = 0

    def __add__(self, other: "Coverage") -> "Coverage":
        return Coverage(*(a + b for a, b in zip(vars(self).values(), vars(other).values(),
                                                strict=True)))  # fmt: skip

    def summary(self) -> dict[str, float]:
        weekdays = self.days - self.weekend_days
        return {
            "coverage": round(self.inside / self.days, 3),
            "coverage_on_weekdays": round((self.inside - self.weekend_inside) / weekdays, 3),
            "coverage_on_weekends": round(self.weekend_inside / self.weekend_days, 3),
            "mean_width_relative_to_volume": round(self.width / self.volume, 3),
        }


def run_intervals(task: tuple[Dataset, str]) -> dict[str, dict[Key, Coverage]]:
    """LabFlow's intervals, next to the simplest alternative: pure chance around the forecast."""
    dataset, scenario = task
    counts = dataset.counts if scenario == SCENARIOS[0] else after_change(dataset)
    result: dict[str, dict[Key, Coverage]] = {"as_shipped": {}, "poisson": {}}
    tail = (1 - CONFIG.coverage) / 2
    for s, row in zip(dataset.series, counts, strict=True):
        past = walk_forward(row, lambda known: weekday_smoothing(known, CONFIG))
        for origin in origins_of(scenario, len(row)):
            days = np.arange(origin, origin + HORIZON)
            weekend = (days + dataset.weekday) % WEEK >= 5
            expected = past.at(origin)
            chance = (poisson.ppf(tail, expected), poisson.ppf(1 - tail, expected))
            for name, (low, high) in {
                "as_shipped": past.interval(origin, CONFIG),
                "poisson": chance,
            }.items():
                inside = (row[days] >= low) & (row[days] <= high)
                key = (s.measure, s.level)
                result[name][key] = result[name].get(key, Coverage()) + Coverage(
                    HORIZON, int(inside.sum()), int(weekend.sum()), int(inside[weekend].sum()),
                    float((high - low).sum()), float(row[days].sum()),
                )  # fmt: skip
    return result


# Results


def relative_error(results: Sequence[Result]) -> float:
    """Mean absolute error compared with the baseline: the geometric mean over all levels.

    Each level counts the same. Otherwise the few series with large counts would decide alone.
    """
    ratios = []
    for key in results[0].errors:
        errors = total(r.errors[key] for r in results)
        ratios.append(errors.absolute / errors.baseline)
    return float(np.exp(np.mean(np.log(ratios))))


def target_mape(results: Sequence[Result]) -> float:
    errors = total(r.errors[TARGET] for r in results)
    return errors.relative / (errors.forecasts - errors.zero_days)


def draws(datasets: int, rounds: int = 2_000) -> Any:
    """Datasets drawn again and again. All methods get the same draws."""
    return np.random.default_rng(0).integers(datasets, size=(rounds, datasets))


def interval(values: Sequence[float]) -> list[float]:
    low, high = np.percentile(values, [2.5, 97.5])
    return [round(float(low), 4), round(float(high), 4)]


def report(results: Sequence[Result], shipped: Sequence[Result]) -> dict[str, Any]:
    drawn = [[int(i) for i in row] for row in draws(len(results))]
    relative = [relative_error([results[i] for i in row]) for row in drawn]
    reference = [relative_error([shipped[i] for i in row]) for row in drawn]
    levels = {}
    for measure, level in product(Measure, Level):
        if (measure, level) in results[0].errors:
            metrics = total(r.errors[measure, level] for r in results).metrics() or {}
            del metrics["interval_coverage"]
            levels[f"{level.value} ({measure.value})"] = metrics
    return {
        "relative_error": round(relative_error(results), 4),
        "relative_error_interval": interval(relative),
        "relative_error_divided_by_as_shipped_interval": interval(
            [a / b for a, b in zip(relative, reference, strict=True)]
        ),
        "target_mape": round(target_mape(results), 4),
        "target_mape_interval": interval([target_mape([results[i] for i in row]) for row in drawn]),
        "target_mape_by_dataset": [round(target_mape([r]), 4) for r in results],
        "target_mape_by_day_ahead": [
            round(e.relative / (e.forecasts - e.zero_days), 4)
            for e in (total(r.by_day_ahead[h] for r in results) for h in range(HORIZON))
        ],
        "levels": levels,
    }


def report_intervals(found: Sequence[dict[str, dict[Key, Coverage]]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in found[0]:
        by_level = {
            key: sum((f[name][key] for f in found), Coverage()) for key in found[0][name]
        }  # fmt: skip
        result[name] = {
            f"{level.value} ({measure.value})": by_level[measure, level].summary()
            for measure, level in product(Measure, Level)
            if (measure, level) in by_level
        }
    return result


def table(scenario: str, results: dict[str, Any]) -> str:
    lines = [f"\n{scenario}\n{'method':24} error vs naive (95% interval)   MAPE of all samples"]
    for name, entry in results.items():
        low, high = entry["relative_error_interval"]
        lines.append(
            f"{name:24} {entry['relative_error']:8.3f}  ({low:.3f} to {high:.3f})"
            f"  {entry['target_mape']:16.1%}"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=RESERVED)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    began = time.perf_counter()

    with template(), ProcessPoolExecutor(WORKERS) as pool:
        datasets = list(pool.map(read_dataset, args.seeds))
    names = [*methods(), LIMIT]
    scenarios: dict[str, Any] = {}
    with ProcessPoolExecutor(CORES) as pool:
        # The slowest methods start first, so that no core waits for them at the end.
        order = sorted(names, key=lambda n: n not in ("sarima", "holt_winters"))
        tasks = [(d, s, n) for n in order for s in SCENARIOS for d in datasets]
        done = {(t[2], t[1], t[0].seed): r for t, r in zip(tasks, pool.map(run_method, tasks),
                                                           strict=True)}  # fmt: skip
        for scenario in SCENARIOS:
            found = {n: [done[n, scenario, d.seed] for d in datasets] for n in names}
            coverage = list(pool.map(run_intervals, [(d, scenario) for d in datasets]))
            scenarios[scenario] = {
                "origins": list(origins_of(scenario, datasets[0].counts.shape[1])),
                "methods": {n: report(r, found[SHIPPED]) for n, r in found.items()},
                "intervals": report_intervals(coverage),
            }
            print(table(scenario, scenarios[scenario]["methods"]))
    content = {
        "date": datetime.now(UTC).date().isoformat(),
        "seeds": args.seeds,
        "rules": "docs/FORECASTING.md",
        "days": datasets[0].counts.shape[1],
        "series": len(datasets[0].series),
        "baseline": BASELINE,
        "as_shipped": f"{SHIPPED} {version_of(CONFIG)}",
        "statsmodels": statsmodels.__version__,
        "scikit_learn": sklearn.__version__,
        "scenarios": scenarios,
    }
    args.out.write_text(json.dumps(content, indent=2) + "\n")
    print(f"\n{time.perf_counter() - began:.0f} s")


if __name__ == "__main__":
    main()
