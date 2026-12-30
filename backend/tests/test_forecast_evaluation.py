"""The comparison of forecasting methods: fair, and free of knowledge about the future."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

import forecast_benchmark as benchmark
import numpy as np
import pytest
from forecast_methods import BASELINE, SHIPPED, _features, methods

from app.forecasting.backtest import Errors, compare
from app.forecasting.history import Floats, Level, Series
from app.forecasting.store import forecast_series
from app.models.analysis import Measure
from tests.test_forecasting import CONFIG, PATTERN, history, noisy, weeks

NORMAL, CHANGED = benchmark.SCENARIOS
TOTAL = Series(Measure.SAMPLES)
LAB = Series(Measure.TESTS, 1)
MANIFEST = {
    "config": {
        "start": "2026-01-01",  # a Thursday
        "workload": {"saturday_factor": 0.5, "sunday_factor": 0.35, "annual_growth": 0.1},
    }
}


def dataset(seed: int = 0, days: int = 180) -> benchmark.Dataset:
    planned, weekday = benchmark.planned_demand(MANIFEST, days)
    rng = np.random.default_rng(seed)
    counts = rng.poisson(np.outer([400, 60], planned)).astype(float)
    return benchmark.Dataset(seed, (TOTAL, LAB), counts, planned, weekday)


SEASONAL = [name for name in methods() if name not in ("historical_mean", "naive")]


@pytest.mark.parametrize("name", SEASONAL)
def test_every_seasonal_method_continues_a_regular_week(name: str) -> None:
    # A little noise, because some methods cannot be fitted to perfect data.
    noise = np.random.default_rng(0).normal(0, 0.5, (3, 90))
    counts = np.outer([1, 2, 5], weeks(13)[:90]) + noise
    expected = np.outer([1, 2, 5], weeks(14)[90:97])
    assert methods()[name](counts) == pytest.approx(expected, rel=0.08)


def test_the_two_plain_methods() -> None:
    counts = np.array([weeks(8)[:52]])
    assert methods()["naive"](counts).tolist() == [[PATTERN[2]] * 7]
    assert methods()["historical_mean"](counts)[0] == pytest.approx(np.full(7, counts.mean()))
    four = methods()["weekday_mean_4_weeks"](np.array([np.repeat([9, 1, 2, 3, 4], 7)]) * 1.0)
    assert four.tolist() == [[2.5] * 7]


@pytest.mark.parametrize("name", list(methods()))
def test_forecasts_are_never_negative_or_undefined(name: str) -> None:
    counts = np.array([noisy(70, 1, 0.02), noisy(70, 2, 1), np.zeros(70)])
    predicted = methods()[name](counts)
    assert predicted.shape == (3, 7)
    assert (predicted >= 0).all()
    assert np.isfinite(predicted).all()


def test_learning_never_uses_what_an_origin_could_not_know() -> None:
    counts = np.array([noisy(120, 1), noisy(120, 2)])
    changed = counts.copy()
    changed[:, 80:] = 9_999
    for one, other in zip(_features(counts, 80), _features(changed, 80), strict=True):
        assert (one == other).all()
    features, scale = _features(counts, 80)
    # Three days ahead: weekday, distance, and the same weekday one and four weeks earlier.
    assert features[1, 3, :2].tolist() == [83 % 7, 3]
    assert features[1, 3, 2] == counts[1, 76] / scale[1]
    assert features[1, 3, 5] == counts[1, 55] / scale[1]


def test_fitted_methods_reuse_parameters_but_not_old_data() -> None:
    """The second call must see the newest days, although nothing is estimated again."""
    counts = np.array([noisy(100, 3)])
    for name in ("holt_winters", "sarima"):
        method: Any = methods()[name]
        method(counts[:, :92])
        known = dict(method.parameters)
        risen = counts.copy()
        risen[:, 92:] *= 3
        higher, lower = method(risen), method(counts)
        assert (higher > lower).all()
        assert all(method.parameters[key] is known[key] for key in known)


def test_the_benchmark_measures_what_the_application_forecasts() -> None:
    counts = noisy(100)
    shipped = methods()[SHIPPED](np.array([counts]))[0]
    days = forecast_series(history(counts), Series(Measure.TESTS), CONFIG).days[-7:]
    assert [d.predicted for d in days] == shipped.tolist()


@pytest.mark.parametrize("name", SEASONAL)
def test_small_counts_are_not_shifted(name: str) -> None:
    """Some methods add one to every count, and must take it away again."""
    counts = 4 + np.random.default_rng(0).normal(0, 0.1, (2, 90))
    assert methods()[name](counts) == pytest.approx(np.full((2, 7), 4), abs=0.3)


# Rules


def test_start_days_reach_every_weekday_and_never_overlap() -> None:
    for scenario, first in ((NORMAL, 60), (CHANGED, 107)):
        origins = benchmark.origins_of(scenario, 180)
        assert origins[0] == first
        assert origins[-1] + 7 <= 180
        assert origins.step > 7
        assert {origin % 7 for origin in origins} == set(range(7))


def test_planned_demand_follows_the_simulator() -> None:
    planned, weekday = benchmark.planned_demand(MANIFEST, 366)
    assert weekday == date(2026, 1, 1).weekday() == 3
    assert planned[:5] == pytest.approx([1, 1, 0.5, 0.35, 1], rel=2e-3)
    assert planned[364] == pytest.approx(1.1, rel=1e-3)


def test_a_change_only_affects_later_days() -> None:
    data = dataset()
    changed = benchmark.after_change(data)
    assert (changed[:, :100] == data.counts[:, :100]).all()
    share = changed[:, 100:].sum() / data.counts[:, 100:].sum()
    assert share == pytest.approx(0.7, abs=0.01)
    assert (benchmark.after_change(data) == changed).all()


@pytest.mark.parametrize("scenario", benchmark.SCENARIOS)
def test_the_limit_leaves_only_chance(scenario: str) -> None:
    data = dataset()
    counts = data.counts if scenario == NORMAL else benchmark.after_change(data)
    errors = (counts - benchmark.limit(data, counts, scenario)) / np.sqrt(
        np.outer([400, 60], data.planned)
    )
    assert np.mean(errors**2) == pytest.approx(1 if scenario == NORMAL else 0.86, abs=0.12)
    known, best = (
        benchmark.run_method((data, scenario, name)).errors[Measure.SAMPLES, Level.TOTAL].absolute
        for name in (BASELINE, benchmark.LIMIT)
    )
    assert best < known


def test_methods_are_scored_on_the_right_days() -> None:
    data = dataset()
    seen = []

    def spy(counts: Floats) -> Floats:
        seen.append(counts.shape[1])
        assert (counts == data.counts[:, : counts.shape[1]]).all()
        # Wrong by exactly three on each day.
        return data.counts[:, counts.shape[1] : counts.shape[1] + 7] + 3

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(benchmark, "methods", lambda: {"spy": spy})
        result = benchmark.run_method((data, NORMAL, "spy"))
    assert seen == list(benchmark.origins_of(NORMAL, 180))
    total = result.errors[Measure.SAMPLES, Level.TOTAL]
    assert total.forecasts == 7 * len(seen)
    assert total.absolute == 3 * total.forecasts
    naive = sum(np.abs(data.counts[0, o : o + 7] - data.counts[0, o - 7 : o]).sum() for o in seen)
    assert total.baseline == naive
    assert [e.forecasts for e in result.by_day_ahead] == [len(seen)] * 7
    assert sum(e.relative for e in result.by_day_ahead) == pytest.approx(total.relative)


# Results


def result(absolute: float, baseline: float = 10, relative: float = 1) -> benchmark.Result:
    errors = replace(Errors(), forecasts=10, volume=100, absolute=absolute, squared=absolute,
                     relative=relative, baseline=baseline)  # fmt: skip
    level = (Measure.TESTS, Level.LABORATORY)
    return benchmark.Result({benchmark.TARGET: errors, level: errors + errors}, (errors,) * 7)


def test_every_level_counts_the_same() -> None:
    one = result(5)
    small = (Measure.TESTS, Level.LABORATORY)
    other = benchmark.Result(one.errors | {small: replace(one.errors[small], absolute=80)}, ())
    assert benchmark.relative_error([one]) == pytest.approx(0.5)
    assert benchmark.relative_error([other]) == pytest.approx((0.5 * 4) ** 0.5)


def test_the_report_compares_methods_on_the_same_draws() -> None:
    shipped = [result(5, relative=1), result(7, relative=2), result(4, relative=3)]
    twice = [result(10), result(14), result(8)]
    assert (benchmark.draws(3) == benchmark.draws(3)).all()
    report = benchmark.report(twice, shipped)
    assert report["relative_error_divided_by_as_shipped_interval"] == [2.0, 2.0]
    own = benchmark.report(shipped, shipped)
    assert own["target_mape"] == 0.2
    assert own["target_mape_by_dataset"] == [0.1, 0.2, 0.3]
    low, high = own["relative_error_interval"]
    assert own["relative_error"] == pytest.approx(16 / 30, abs=1e-4)
    assert low < own["relative_error"] < high
    assert set(own["levels"]) == {"total (samples)", "laboratory (tests)"}


def test_interval_coverage_is_counted_by_kind_of_day() -> None:
    found = benchmark.run_intervals((dataset(), NORMAL))
    assert set(found) == {"as_shipped", "poisson"}
    for name, levels in found.items():
        summary = levels[Measure.SAMPLES, Level.TOTAL].summary()
        # Pure chance is all there is in this dataset, so here both must be right.
        assert 0.8 <= summary["coverage"] <= 0.99, name
        assert levels[Measure.SAMPLES, Level.TOTAL].days == 7 * 15
        assert levels[Measure.SAMPLES, Level.TOTAL].weekend_days == 2 * 15
    counted = benchmark.Coverage(7, 5, 2, 1, 20, 100) + benchmark.Coverage(7, 6, 2, 2, 30, 100)
    assert counted.summary() == {
        "coverage": round(11 / 14, 3),
        "coverage_on_weekdays": 0.8,
        "coverage_on_weekends": 0.75,
        "mean_width_relative_to_volume": 0.25,
    }


def test_the_weekend_is_the_weekend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Intervals that only contain the small counts of Saturdays and Sundays."""
    data = dataset()

    class Low:
        def at(self, origin: int) -> Floats:
            return np.full(7, 100.0)

        def interval(self, origin: int, config: Any) -> tuple[Floats, Floats]:
            return np.zeros(7), np.full(7, 270.0)

    fake: Callable[..., Any] = lambda *_: Low()  # noqa: E731
    monkeypatch.setattr(benchmark, "walk_forward", fake)
    summary = benchmark.run_intervals((data, NORMAL))["as_shipped"][benchmark.TARGET].summary()
    assert (summary["coverage_on_weekdays"], summary["coverage_on_weekends"]) == (0, 1)


def test_the_tables_name_every_method() -> None:
    entry = {"relative_error": 0.7, "relative_error_interval": [0.6, 0.8], "target_mape": 0.05}
    lines = benchmark.table(NORMAL, {"one": entry, "two": entry})
    assert "one" in lines
    assert "5.0%" in lines
    assert compare(np.ones(1), np.ones(1), (np.zeros(1), np.ones(1)), np.ones(1)).covered == 1
