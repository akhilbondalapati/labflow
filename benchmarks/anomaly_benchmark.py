"""Score anomaly detection on datasets with a known answer, by fixed rules.

Run with `make benchmark-anomalies`. The rules are in docs/ANOMALY_DETECTION.md. Every dataset is
generated, ingested into a database of its own (labflow_evaluation, replaced each time) and read
back, so the detectors see exactly what they see in LabFlow.
"""

import argparse
import json
import os
import subprocess
import tempfile
import time
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import repeat
from pathlib import Path
from typing import Any

import numpy as np
import sklearn
from scipy.stats import binom, nbinom, norm
from sklearn.metrics import average_precision_score
from sqlalchemy import Engine, create_engine, make_url, text

from anomaly_methods import METHODS, gather
from anomaly_scoring import (
    CAUSES,
    KINDS,
    SMALLEST,
    Anomaly,
    Raised,
    Tally,
    alerts_of,
    f1,
    judge,
    open_hours,
    read_answer_key,
    tolerance,
    trouble,
)
from app.anomaly_detection.alerts import ready_from
from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.detectors import Signal
from app.anomaly_detection.observations import Bools, Floats, Ints, Observations, load
from app.anomaly_detection.statistics import DAY
from app.anomaly_detection.store import version_of
from app.core.config import Settings
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest, ingestion_engine
from app.migrate import MigrationSettings, migrate
from app.models.analysis import Category

RESERVED = tuple(range(101, 111))
FIT_DAYS = 60
CHOOSE = (60 * DAY, 120 * DAY)
SCORE = (120 * DAY, 180 * DAY)
WORKERS = 5  # each needs about 1 GB
OFF = float("inf")
# Every score is roughly in standard deviations, so all methods choose from the same thresholds.
THRESHOLDS = (OFF, 25, 20, 15, 12, 10, 8, 7, 6, 5, 4.5, 4, 3.5, 3, 2.5, 2, 1.5)
SHIPPED = "as_shipped"
# From docs/SIMULATION.md, used only for the limit of what could be found.
DAILY_NOISE = 0.06
TRANSPORT = 35 / 60


@dataclass
class Outcome:
    """What one method did on one dataset at one threshold, for one category."""

    alerts: list[Raised]
    false_hours: int  # in the scoring period
    quiet_hours: int


@dataclass
class Examined:
    """Everything about one dataset that the scores need."""

    anomalies: list[Anomaly]
    findable: set[str]  # with perfect hindsight, see below
    outcomes: dict[tuple[str, Category, float], Outcome]
    laboratories: int
    # For the precision-recall curve: score and truth of every hour in the scoring period.
    hourly: dict[tuple[str, Category], tuple[Floats, Floats]]


def with_threshold(signal: Signal, threshold: float) -> Signal:
    return replace(signal, rule=signal.rule.model_copy(update={"threshold": threshold}))


def examine(data: Observations, anomalies: list[Anomaly], config: DetectionConfig) -> Examined:
    evidence = gather(data, config, FIT_DAYS)
    ready = ready_from(data, config)
    outcomes: dict[tuple[str, Category, float], Outcome] = {}
    hourly: dict[tuple[str, Category], tuple[Floats, Floats]] = {}
    scored = slice(*SCORE)

    def add(key: tuple[str, Category, float], signal: Signal) -> None:
        alerts = alerts_of(signal, ready, data)
        quiet = ~trouble(signal, anomalies, data, tolerance(signal.category))[:, scored]
        false = int((open_hours(signal, alerts)[:, scored] & quiet).sum())
        old = outcomes.get(key, Outcome([], 0, 0))
        outcomes[key] = Outcome(
            old.alerts + alerts, old.false_hours + false, old.quiet_hours + int(quiet.sum())
        )

    for signal in evidence.signals:
        add((SHIPPED, signal.category, signal.rule.threshold), signal)
    for name, method in METHODS.items():
        for signal in method(evidence):
            for threshold in THRESHOLDS:
                add((name, signal.category, threshold), with_threshold(signal, threshold))
            # Hours just after an anomaly are left out: an alert may still be right or wrong.
            during = trouble(signal, anomalies, data, 0)[:, scored]
            clear = (
                during | ~trouble(signal, anomalies, data, tolerance(signal.category))[:, scored]
            )
            matters = signal.effect[:, scored] >= signal.rule.least_effect
            score = np.where(matters, np.maximum(signal.score[:, scored], -30), -30)[clear]
            old_score, old_truth = hourly.get((name, signal.category), (np.zeros(0), np.zeros(0)))
            hourly[name, signal.category] = (
                np.concatenate([old_score, score]),
                np.concatenate([old_truth, during[clear]]),
            )
    laboratories = len({place.laboratory for place in data.departments})
    return Examined(anomalies, hindsight(data, anomalies, config), outcomes, laboratories, hourly)


# Thresholds


def total(tallies: Sequence[Tally]) -> Tally:
    return sum(tallies, Tally())


def choose_thresholds(datasets: Sequence[Examined], method: str) -> dict[Category, float]:
    """The thresholds with the best F1 on days 61 to 120, one category after the other.

    The categories depend on each other, because an anomaly counts as found when any alert finds
    it. So this goes through them until nothing improves. It starts with all of them off.
    """
    tallies = {
        (category, threshold): total([
            judge(d.outcomes[method, category, threshold].alerts, d.anomalies, CHOOSE, SMALLEST)
            for d in datasets
        ])
        for category in CAUSES
        for threshold in THRESHOLDS
    }  # fmt: skip
    chosen = dict.fromkeys(CAUSES, OFF)
    best = 0.0
    while True:
        before = best
        for category in CAUSES:
            others = total([tallies[c, t] for c, t in chosen.items() if c != category])
            for threshold in THRESHOLDS:
                score = (others + tallies[category, threshold]).f1
                if score > best + 1e-9:
                    best, chosen[category] = score, threshold
        if best == before:
            return chosen


# Results


def _tallies(
    datasets: Sequence[Examined], method: str, thresholds: dict[Category, float], smallest: int
) -> list[Tally]:
    return [
        judge(
            [a for c, t in thresholds.items() for a in d.outcomes[method, c, t].alerts],
            d.anomalies, SCORE, smallest,
        )
        for d in datasets
    ]  # fmt: skip


def interval(scores: Floats) -> list[float]:
    low, high = np.percentile(scores, [2.5, 97.5])
    return [round(float(low), 3), round(float(high), 3)]


def resampled(tallies: Sequence[Tally], rounds: int = 2_000) -> Floats:
    """F1 for datasets drawn again and again. The same draws are used for every method."""
    rng = np.random.default_rng(0)
    counts = np.array([
        [t.correct.total(), t.false.total(), len(t.found), len(t.anomalies)] for t in tallies
    ])  # fmt: skip
    drawn = counts[rng.integers(len(counts), size=(rounds, len(counts)))].sum(axis=1)
    correct, false, found, anomalies = drawn.T.astype(float)
    precision = correct / np.maximum(correct + false, 1)
    recall = found / np.maximum(anomalies, 1)
    return np.asarray(2 * precision * recall / np.maximum(precision + recall, 1e-9))


def summary(tally: Tally) -> dict[str, Any]:
    return {
        "precision": round(tally.precision, 3),
        "recall": round(tally.recall, 3),
        "f1": round(tally.f1, 3),
        "precision_if_repeats_were_false": round(tally.strict_precision, 3),
        "alerts_correct_false_repeated": [
            tally.correct.total(), tally.false.total(), tally.repeated.total()
        ],
        "anomalies_found_of": [len(tally.found), len(tally.anomalies)],
    }  # fmt: skip


def report(
    datasets: Sequence[Examined], method: str, thresholds: dict[Category, float]
) -> tuple[dict[str, Any], Floats]:
    """All results of one method, and its resampled F1 to compare it with the others."""
    large = _tallies(datasets, method, thresholds, SMALLEST)
    every = _tallies(datasets, method, thresholds, 0)
    tally, everything = total(large), total(every)
    outcomes = {
        c: [d.outcomes[method, c, t] for d in datasets] for c, t in thresholds.items()
    }  # fmt: skip
    false = {c: sum(o.false_hours for o in found) for c, found in outcomes.items()}
    quiet = {c: sum(o.quiet_hours for o in found) for c, found in outcomes.items()}
    scores = "statistical" if method == SHIPPED else method  # the same scores
    areas = {}
    for c in CAUSES:
        score, truth = (
            np.concatenate([d.hourly[scores, c][part] for d in datasets]) for part in (0, 1)
        )
        areas[c] = average_precision_score(truth, score) if truth.any() else 0.0
    weeks = (SCORE[1] - SCORE[0]) / DAY / 7 * sum(d.laboratories for d in datasets)
    samples = resampled(large)
    kinds = {}
    for kind in KINDS:
        members = [i for i, k in tally.anomalies.items() if k == kind]
        delays = [tally.found[i] for i in members if i in tally.found]
        small = [i for i, k in everything.anomalies.items() if k == kind]
        findable = set().union(*(d.findable for d in datasets))
        kinds[kind] = {
            "found_of": [len(delays), len(members)],
            "findable_with_hindsight": sum(i in findable for i in members),
            "found_of_all_sizes": [sum(i in everything.found for i in small), len(small)],
            "median_delay_hours": round(float(np.median(delays)), 1) if delays else None,
        }
    return {
        "at_least_10_records": summary(tally) | {"f1_interval": interval(samples)},
        "all_sizes": summary(everything) | {"f1_interval": interval(resampled(every))},
        "f1_by_dataset": [round(t.f1, 3) for t in large],
        "false_positive_rate": round(sum(false.values()) / sum(quiet.values()), 6),
        "false_alerts_per_laboratory_and_week": round(tally.false.total() / weeks, 3),
        "median_delay_hours": round(float(np.median(list(tally.found.values()) or [0])), 1),
        "mean_pr_auc": round(float(np.mean(list(areas.values()))), 3),
        "by_kind": kinds,
        "by_category": {
            c.value: {
                "threshold": None if thresholds[c] == OFF else thresholds[c],
                "correct_false_repeated": [
                    tally.correct[c.value], tally.false[c.value], tally.repeated[c.value]
                ],
                "false_positive_rate": round(false[c] / quiet[c], 6),
                "pr_auc": round(float(areas[c]), 3),
            }
            for c in CAUSES
        },
    }, samples  # fmt: skip


def limit(datasets: Sequence[Examined]) -> dict[str, Any]:
    """The best possible recall, and the F1 of a method that reaches it without a false alarm."""
    result: dict[str, Any] = {}
    for label, smallest in (("at_least_10_records", SMALLEST), ("all_sizes", 0)):
        counted = [
            (a.id in d.findable)
            for d in datasets
            for a in d.anomalies
            if SCORE[0] <= a.start < SCORE[1] and a.size >= smallest
        ]
        recall = sum(counted) / len(counted)
        result[label] = {
            "findable_of": [sum(counted), len(counted)],
            "recall": round(recall, 3),
            "f1_without_false_alarms": round(f1(1.0, recall), 3),
        }
    return result


def evaluate(datasets: Sequence[Examined], config: DetectionConfig) -> Any:
    shipped = {c: getattr(config, c.value).threshold for c in CAUSES}
    settings = {(SHIPPED, SHIPPED): shipped}
    settings |= {(name, name): choose_thresholds(datasets, name) for name in METHODS}
    results = {}
    reference: Floats | None = None
    for (label, method), thresholds in settings.items():
        results[label], samples = report(datasets, method, thresholds)
        if reference is None:
            reference = samples
        else:
            results[label]["f1_minus_as_shipped_interval"] = interval(samples - reference)
    return results


# How much could be found at all


def hindsight(
    data: Observations, anomalies: Sequence[Anomaly], config: DetectionConfig
) -> set[str]:
    """The anomalies that stand out from chance, for someone who knows exactly where to look.

    For counts, no test is better than comparing the number inside the anomaly with what is usual
    there. Here the exact time, the usual rate (from all 180 days) and the ordinary variation of
    demand are given. What still looks like chance at LabFlow's thresholds could only be found
    with more false alarms. It is a close estimate, not a proof: the moment at which a spike or a
    surge acts is not stored and is taken from the typical delay.

    Only the three kinds that are measured by counting are judged. The others count as findable.
    """

    def inside(times: Floats, a: Anomaly, later: float = 0) -> Bools:
        return (times >= a.start + later) & (times < a.end + later)

    def calm(times: Floats, place: Ints) -> Bools:
        clear = ~np.isnan(times)
        for a in anomalies:
            clear &= ~((place == a.department) & (times > a.start) & (times <= a.end + 6))
        return clear

    _, first = np.unique(data.sample, return_index=True)
    arrived, home = data.arrived[first], data.department[first]
    by_department = [np.sort(arrived[home == d]) for d in range(len(data.departments))]
    normal = calm(data.ended, data.department)
    failures = data.failed[normal].mean()
    rejected = calm(data.rejected, data.rejected_department).sum()
    rejections = rejected / (rejected + calm(data.arrived, data.department).sum())

    found = set()
    for a in anomalies:
        if a.kind == "error_burst":
            # A test is affected if it starts during the burst.
            here = inside(data.started, a) & (data.instrument == a.instrument)
            here &= ~np.isnan(data.ended)
            count, trials = data.failed[here].sum(), here.sum()
            tail, needed = binom.sf(count - 1, trials, failures), config.failure_rate
        elif a.kind == "rejection_surge":
            # A row is affected if its test ends during the surge. Rejected rows are dated by
            # their arrival.
            here = data.department == a.department
            delay = float(np.nanmedian(data.ended[here] - data.arrived[here]))
            rows = inside(data.rejected, a, -delay) & (data.rejected_department == a.department)
            count = rows.sum()
            trials = count + (inside(data.ended, a) & here).sum()
            tail, needed = binom.sf(count - 1, trials, rejections), config.rejection_rate
        elif a.kind == "workload_spike":
            # More samples are collected, and they arrive after the transport.
            begin, end = a.start + TRANSPORT, a.end + TRANSPORT
            times = by_department[a.department]
            # The same hours of the same weekday, in every other week without trouble.
            weeks = [
                np.diff(np.searchsorted(times, [begin + shift, end + shift]))
                for shift in range(-26 * 7 * DAY, 27 * 7 * DAY, 7 * DAY)
                if begin + shift >= 0 and end + shift <= data.hours
                and not any(
                    b.department == a.department and b.start < end + shift and begin + shift < b.end
                    for b in anomalies
                )
            ]  # fmt: skip
            usual = max(float(np.mean(weeks)), 0.1)
            count = inside(times, a, TRANSPORT).sum()
            shape = 1 / DAILY_NOISE**2
            tail, needed = nbinom.sf(count - 1, shape, shape / (shape + usual)), config.workload
        else:
            found.add(a.id)
            continue
        if norm.isf(tail) >= needed.threshold:
            found.add(a.id)
    return found


# Datasets


TEMPLATE = "labflow_evaluation"


def urls_of(database: str) -> tuple[str, str]:
    """The addresses of a database for its owner and for the API's restricted role."""
    urls = (os.environ["LABFLOW_MIGRATION_DATABASE_URL"], os.environ["LABFLOW_DATABASE_URL"])
    owner, api = (
        make_url(url).set(database=database).render_as_string(hide_password=False) for url in urls
    )
    return owner, api


@contextmanager
def database(name: str, template: str = "template1") -> Iterator[Engine]:
    """A database that replaces an earlier one of this name and is removed afterwards."""
    owner, api = urls_of(name)
    admin = create_engine(make_url(owner).set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = ingestion_engine(Settings.model_validate({"database_url": api}))
    drop = text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    try:
        with admin.connect() as connection:
            connection.execute(drop)
            connection.execute(text(f"CREATE DATABASE {name} TEMPLATE {template}"))
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(drop)
        admin.dispose()


@contextmanager
def template() -> Iterator[None]:
    """An empty LabFlow database. Copying it is safe to do several times at once, and migrating
    is not."""
    with database(TEMPLATE) as engine:
        owner, api = urls_of(TEMPLATE)
        migrate(MigrationSettings.model_validate(
            {"migration_database_url": owner, "database_url": api}))  # fmt: skip
        with engine.begin() as connection:
            store_catalog(connection, read_catalog(DEFAULT_CATALOG))
        engine.dispose()  # A database with open connections cannot be copied.
        yield


def generate(seed: int, folder: Path) -> Path:
    """The simulator is a separate project, so it runs as a separate program."""
    out = folder / f"seed{seed}"
    subprocess.run(
        ["uv", "run", "python", "-m", "labsim", "--seed", str(seed), "--out", str(out)],
        cwd=Path(__file__).parent.parent / "simulation",
        env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
        check=True, capture_output=True,
    )  # fmt: skip
    return out


def run_dataset(seed: int, config: DetectionConfig) -> Examined:
    """From the simulator to the alerts, the way that real data would go."""
    with tempfile.TemporaryDirectory() as folder:
        out = generate(seed, Path(folder))
        with database(f"{TEMPLATE}_{seed}", TEMPLATE) as engine:
            (run,) = ingest(engine, [out / "source" / "records.csv"])
            assert run.error is None, run.error
            with engine.connect() as connection:
                data = load(connection)
        assert data is not None
        anomalies = read_answer_key(out / "ground_truth" / "episodes.csv", data, f"{seed}:")
    print(f"seed {seed}: {len(data.sample):,} tests, {len(anomalies)} anomalies", flush=True)
    return examine(data, anomalies, config)


def table(results: dict[str, Any]) -> str:
    lines = [f"{'method':31} precision recall    F1  (95% interval)  false alarms*  delay"]
    for name, entry in results.items():
        main = entry["at_least_10_records"]
        low, high = main["f1_interval"]
        lines.append(
            f"{name:31} {main['precision']:9.2f} {main['recall']:6.2f} {main['f1']:5.2f}"
            f"  ({low:.2f} to {high:.2f})  {entry['false_alerts_per_laboratory_and_week']:12.2f}"
            f"  {entry['median_delay_hours']:4.1f} h"
        )
    return "\n".join([*lines, "* per laboratory and week"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=RESERVED)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    began = time.perf_counter()
    config = DetectionConfig()

    with template(), ProcessPoolExecutor(WORKERS) as pool:
        datasets = list(pool.map(run_dataset, args.seeds, repeat(config)))
    results = evaluate(datasets, config)
    content = {
        "date": datetime.now(UTC).date().isoformat(),
        "seeds": args.seeds,
        "rules": "docs/ANOMALY_DETECTION.md",
        "days": {"fit": [1, FIT_DAYS], "choose": [61, 120], "score": [121, 180]},
        "smallest_anomaly": SMALLEST,
        "detector_version": version_of(config),
        "scikit_learn": sklearn.__version__,
        "limit": limit(datasets),
        "methods": results,
    }
    args.out.write_text(json.dumps(content, indent=2) + "\n")
    print(table(results))
    best = content["limit"]["at_least_10_records"]
    print(f"Findable with hindsight: {best['findable_of']}, F1 at most"
          f" {best['f1_without_false_alarms']}. {time.perf_counter() - began:.0f} s")  # fmt: skip


if __name__ == "__main__":
    main()
