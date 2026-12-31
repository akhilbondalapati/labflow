"""Draw the charts of the documentation from the saved results. Run with `make charts`.

It reads the results the same way as the API. The same results always give the same files, and each
file names the results it was made from, so a test can tell whether it is current.
"""

import argparse
import hashlib
import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib as mpl
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import LogLocator, NullLocator

from app.benchmarks import JUDGED, TARGET_F1, read_benchmarks
from app.schemas.performance import Benchmarks, Comparison, IngestionMeasurement

ROOT = Path(__file__).parent.parent
RESULTS = ROOT / "benchmarks" / "results"
CHARTS = ROOT / "docs" / "charts"

# As in the interface.
INK, MUTED, GRID, LINE = "#17212b", "#55626f", "#e7e9ec", "#dde1e5"
BLUE, ORANGE = "#257de0", "#f47230"
STYLE: Any = {
    "svg.hashsalt": "labflow",  # otherwise the names inside the file are random
    "font.family": "DejaVu Sans",  # comes with matplotlib, so it is the same everywhere
    "font.size": 9,
    "text.color": INK,
    "axes.labelcolor": MUTED,
    "axes.edgecolor": LINE,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "xtick.color": MUTED,
    "ytick.color": INK,
    "axes.axisbelow": True,
}


@dataclass(frozen=True)
class Bar:
    name: str
    value: float
    low: float
    high: float
    in_use: bool = True


def bars(axes: Axes, title: str, found: Sequence[Bar], show: Callable[[float], str]) -> None:
    """One bar for each, with a line from the lowest to the highest run or end of the interval."""
    places = range(len(found))
    axes.barh(
        places,
        [bar.value for bar in found],
        height=0.55,
        color=[BLUE if bar.in_use else "#a9cbf3" for bar in found],
    )
    axes.hlines(places, [b.low for b in found], [b.high for b in found], color=INK, linewidth=1.2)
    furthest = max(bar.high for bar in found)
    for place, bar in zip(places, found, strict=True):
        axes.text(
            max(bar.value, bar.high) + furthest * 0.02, place, show(bar.value), va="center",
            # A target may be behind it.
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1}, zorder=3,
        )  # fmt: skip
    axes.set_xlim(0, furthest * 1.22)
    finish(axes, title, [bar.name for bar in found])


def dots(axes: Axes, title: str, names: Sequence[str], series: dict[str, Sequence[float]]) -> None:
    """One question answered in several ways. On this scale, equal steps are equal factors."""
    colors = [ORANGE, BLUE, "#00b894"]
    for place in range(len(names)):
        there = [found[place] for found in series.values()]
        axes.hlines(place, min(there), max(there), color=LINE, linewidth=2.5, zorder=1)
    for (label, values), color in zip(series.items(), colors, strict=False):
        axes.scatter(
            values, range(len(values)),
            s=42, color=color, edgecolor="white", linewidth=1, label=label, zorder=2,
        )  # fmt: skip
    axes.set_xscale("log")
    lowest, highest = min(map(min, series.values())), max(map(max, series.values()))
    # Within a factor of a hundred there is room for more than the powers of ten.
    steps = (1, 2, 5) if highest / lowest < 100 else (1,)
    axes.xaxis.set_major_locator(LogLocator(subs=steps))
    axes.xaxis.set_major_formatter(lambda value, _: f"{value:g} ms")
    axes.xaxis.set_minor_locator(NullLocator())
    axes.legend(
        loc="lower left", bbox_to_anchor=(0, -0.02 - 1.15 / (len(names) + 1)), ncols=3,
        frameon=False, borderaxespad=0, handletextpad=0.2,
    )  # fmt: skip
    finish(axes, title, names)


def finish(axes: Axes, title: str, names: Sequence[str]) -> None:
    axes.set_title(title)
    axes.set_yticks(range(len(names)), names)
    axes.set_ylim(len(names) - 0.4, -0.6)  # the first one on top
    axes.grid(axis="x", color=GRID, linewidth=0.8)
    axes.tick_params(length=0)
    axes.spines[["top", "right", "bottom"]].set_visible(False)


def target(axes: Axes, value: float, label: str) -> None:
    axes.axvline(value, color=MUTED, linewidth=1.2, linestyle=(0, (4, 3)))
    axes.annotate(
        label, (value, 1), xycoords=("data", "axes fraction"), xytext=(3, -2),
        textcoords="offset points", color=MUTED, va="top", fontsize=8,
    )  # fmt: skip


def panels(rows: int, heights: Sequence[int], wide: float = 8.2) -> tuple[Figure, list[Axes]]:
    figure = Figure(figsize=(wide, sum(heights) * 0.3 + rows * 0.75), layout="constrained")
    grid = figure.subplots(rows, 1, squeeze=False, height_ratios=[h + 1 for h in heights])
    return figure, [axes[0] for axes in grid]


def whole(value: float) -> str:
    return f"{value:,.0f}"


def ingestion_chart(found: Benchmarks) -> Figure:
    assert found.ingestion
    groups = {
        "Size of the file, records per second": found.ingestion.file_sizes,
        "Way of writing 20,000 records, records per second": found.ingestion.ways_of_writing,
        "Rows per batch for 100,000 records, records per second": found.ingestion.batch_sizes,
    }
    figure, all_axes = panels(3, [len(group) for group in groups.values()])

    def bar(m: IngestionMeasurement) -> Bar:
        return Bar(m.name, m.records_per_second, m.slowest, m.fastest)

    for axes, (title, group) in zip(all_axes, groups.items(), strict=True):
        bars(axes, title, [bar(m) for m in group], whole)
        axes.xaxis.set_major_formatter(lambda value, _: whole(value))
    return figure


def api_chart(found: Benchmarks) -> Figure:
    assert found.api
    now = {e.name: e.p95_ms for e in found.api.scenarios[0].endpoints}
    # From before the slow queries were replaced. It will never be measured again.
    kinds = json.loads((RESULTS / BEFORE).read_text())["scenarios"][JUDGED]["kinds"]
    earlier = {name: kinds[name]["p95_ms"] for name in now}
    names = sorted(now, key=lambda name: -earlier[name])
    figure, (axes,) = panels(1, [len(names)])
    dots(
        axes,
        "95% of the answers about a month arrive within this time, with 10 clients",
        [name[0].upper() + name[1:] for name in names],
        {"Before": [earlier[n] for n in names], "Now": [now[n] for n in names]},
    )
    target(axes, found.api.target_p95_ms, f"Target: {found.api.target_p95_ms:g} ms")
    return figure


def first_answers_chart(found: Benchmarks) -> Figure:
    assert found.api
    groups = {
        "A month": [c for c in found.api.first_answers if c.question.endswith("month")],
        "A year": [c for c in found.api.first_answers if c.question.endswith("year")],
    }
    figure, all_axes = panels(2, [len(group) + 1 for group in groups.values()])
    for axes, (title, group) in zip(all_axes, groups.items(), strict=True):
        names = [c.question.rsplit(",", 1)[0] for c in group]
        dots(axes, title, [name[0].upper() + name[1:] for name in names], by_way(group))
    return figure


def by_way(group: Sequence[Comparison]) -> dict[str, Sequence[float]]:
    return {
        way.name: [comparison.ways[number].median_ms for comparison in group]
        for number, way in enumerate(group[0].ways)
    }


def queries_chart(found: Benchmarks) -> Figure:
    assert found.api
    assert found.indexes
    indexed = [(q, q.with_index_ms) for q in found.indexes.queries if q.with_index_ms is not None]
    totals = found.api.daily_totals
    figure, all_axes = panels(2, [len(indexed) + 1, len(totals) + 1])
    dots(
        all_axes[0],
        f"With and without the index, {found.indexes.test_results:,} results",
        [q.name.replace("_", " ").capitalize() for q, _ in indexed],
        {
            "Without index": [q.without_index_ms for q, _ in indexed],
            "With index": [fast for _, fast in indexed],
        },
    )
    dots(
        all_axes[1],
        f"Calculated from all results and as the API does it, {found.api.test_results:,} results",
        [c.question[0].upper() + c.question[1:] for c in totals],
        {
            "All results, in PostgreSQL": [c.ways[0].median_ms for c in totals],
            "Totals per day, or NumPy": [c.ways[1].median_ms for c in totals],
        },
    )
    return figure


def detection_chart(found: Benchmarks) -> Figure:
    assert found.detection
    methods = found.detection.methods
    figure, (axes,) = panels(1, [len(methods)])
    title = f"F1 on {found.detection.datasets} datasets, with 95% intervals"
    bars(axes, title, [Bar(m.name, m.f1, m.f1_low, m.f1_high, m.in_use) for m in methods],
         lambda value: f"{value:.2f}")  # fmt: skip
    axes.set_xlim(0, 1)
    target(axes, TARGET_F1, "Target")
    return figure


def forecast_chart(found: Benchmarks) -> Figure:
    assert found.forecasts
    scenarios = found.forecasts.scenarios
    figure, all_axes = panels(2, [len(scenario.methods) for scenario in scenarios])
    for axes, scenario in zip(all_axes, scenarios, strict=True):
        found_bars = [Bar(m.name, m.mape, m.mape_low, m.mape_high, m.in_use)
                      for m in scenario.methods]  # fmt: skip
        title = f"{scenario.name}: error of all samples per day (MAPE), with 95% intervals"
        bars(axes, title, found_bars, lambda value: f"{value:.1%}")
        axes.xaxis.set_major_formatter(lambda value, _: f"{value:.0%}")
        target(axes, found.forecasts.target_mape, "Target")
    return figure


INGESTION, API, BEFORE, INDEXES, ANOMALIES, FORECASTS = (
    "ingestion_benchmark.json", "api_benchmark.json", "api_benchmark_before.json",
    "index_benchmark.json", "anomaly_evaluation.json", "forecast_evaluation.json",
)  # fmt: skip
# Each chart, and the results it is made from.
FIGURES: dict[str, tuple[Callable[[Benchmarks], Figure], tuple[str, ...]]] = {
    "ingestion": (ingestion_chart, (INGESTION,)),
    "api": (api_chart, (API, BEFORE)),
    "first-answers": (first_answers_chart, (API,)),
    "queries": (queries_chart, (INDEXES, API)),
    "anomaly-detection": (detection_chart, (ANOMALIES,)),
    "forecasts": (forecast_chart, (FORECASTS,)),
}


def fingerprint(names: Iterable[str], folder: Path = RESULTS) -> str:
    """Names the exact results behind a chart."""
    return ", ".join(
        f"{name} {hashlib.sha256((folder / name).read_bytes()).hexdigest()[:16]}" for name in names
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=CHARTS)
    args = parser.parse_args()
    draw(args.out)


def draw(folder: Path) -> None:
    found = read_benchmarks(RESULTS)
    folder.mkdir(parents=True, exist_ok=True)
    for name, (make, sources) in FIGURES.items():
        with mpl.rc_context(STYLE):
            metadata: dict[str, Any] = {"Date": None, "Description": fingerprint(sources)}
            make(found).savefig(folder / f"{name}.svg", metadata=metadata)


if __name__ == "__main__":
    main()
