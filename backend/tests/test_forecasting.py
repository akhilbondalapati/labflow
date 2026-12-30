"""The forecasting method, its intervals and its error measures, without a database."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from app.forecasting.backtest import AHEAD, Errors, WalkForward, compare, total, walk_forward
from app.forecasting.config import HORIZON, WARMUP, ForecastConfig, load_config
from app.forecasting.history import Floats, History, Level, Series
from app.forecasting.model import seasonal_naive, weekday_smoothing
from app.forecasting.store import by_level, fingerprint, forecast_series, version_of
from app.models.analysis import Measure

CONFIG = ForecastConfig()
PATTERN = np.array([100, 110, 90, 105, 95, 50, 30], dtype=float)
FIRST = date(2026, 1, 5)
ALL = Series(Measure.TESTS)


def weeks(number: int, pattern: Floats = PATTERN) -> Floats:
    return np.tile(pattern, number)


def noisy(days: int, seed: int = 0, size: float = 1) -> Floats:
    rng = np.random.default_rng(seed)
    return rng.poisson(size * weeks(days // 7 + 1)[:days]).astype(float)


def history(counts: Floats, series: Series = ALL) -> History:
    return History(FIRST, FIRST + timedelta(days=len(counts) - 1), {series: counts})


# The method


@pytest.mark.parametrize("last_day", range(7))
def test_a_steady_week_is_continued_from_any_weekday(last_day: int) -> None:
    counts = weeks(12)[: 70 + last_day]
    expected = weeks(13)[70 + last_day : 77 + last_day]
    assert weekday_smoothing(counts, CONFIG) == pytest.approx(expected)
    assert seasonal_naive(counts) == pytest.approx(expected)


def test_a_day_loses_half_its_weight_in_a_half_life() -> None:
    """Seven days of doubled demand, after eight flat weeks. By hand: with weights that halve
    every seven days, the last week has half of all weight if the past were endless."""
    counts = np.concatenate([np.full(56, 100.0), np.full(7, 200.0)])
    pattern = (8 * 100 + 200) / 9
    weight = 1 - 0.5  # of the last seven days
    everything = 1 - 0.5**9
    level = (200 * weight + 100 * (everything - weight)) / everything / pattern
    assert weekday_smoothing(counts, CONFIG) == pytest.approx(np.full(7, level * pattern))
    slower = weekday_smoothing(counts, CONFIG.model_copy(update={"half_life_days": 60}))
    assert (slower < level * pattern - 20).all()


def test_only_whole_and_recent_weeks_shape_the_pattern() -> None:
    odd = np.concatenate([np.full(70, 7.0), weeks(4)])
    short = CONFIG.model_copy(update={"pattern_weeks": 4})
    assert weekday_smoothing(odd, short) == pytest.approx(PATTERN)
    # Three extra days at the beginning do not make a week.
    extra = np.concatenate([np.full(3, 10_000.0), weeks(4)])
    assert weekday_smoothing(extra, CONFIG) == pytest.approx(PATTERN)


def test_a_place_without_work_is_forecast_as_zero() -> None:
    assert weekday_smoothing(np.zeros(60), CONFIG) == pytest.approx(np.zeros(7))
    closed = weeks(10, np.array([10, 10, 10, 10, 10, 0, 0], dtype=float))
    assert weekday_smoothing(closed, CONFIG)[5:] == pytest.approx([0, 0])


# Backtest and intervals


def predict(counts: Floats) -> Floats:
    return weekday_smoothing(counts, CONFIG)


def test_nothing_looks_ahead() -> None:
    counts = noisy(120)
    changed = np.concatenate([counts[:90], counts[90:] * 5 + 3])
    before, after = walk_forward(counts, predict), walk_forward(changed, predict)
    for origin in range(56, 91):
        assert (before.at(origin) == after.at(origin)).all()
        for one, other in zip(
            before.interval(origin, CONFIG), after.interval(origin, CONFIG), strict=True
        ):
            assert (one == other).all()
    assert (before.at(91) != after.at(91)).any()
    assert len(before.predicted) == 120 - WARMUP + 1


def test_the_last_forecast_uses_everything() -> None:
    counts = noisy(100)
    assert (walk_forward(counts, predict).at(100) == predict(counts)).all()


def test_the_interval_is_the_error_that_most_past_forecasts_stayed_below() -> None:
    """Forecasts of 100, and errors of 0, 1, 2 ... 27 on the 28 days after the warm-up.

    By hand: the first six of these days had 1 to 6 forecasts, together 21, and the others had 7
    each. That makes 175 errors. 80% of 176 is 140.8, so the 141st smallest counts. Up to day n
    there are 21 + 7 * (n - 5) errors, which first reaches 141 on day 23.
    """
    counts = np.concatenate([np.full(WARMUP, 100.0), 100.0 + np.arange(28)])
    past = WalkForward(counts, np.full((29, HORIZON), 100.0))
    low, high = past.interval(56, CONFIG.model_copy(update={"coverage": 0.8}))
    assert (low == 100 - 23).all()
    assert (high == 100 + 23).all()


def test_only_recent_errors_count_for_the_interval() -> None:
    counts = np.full(140, 100.0)
    counts[40:60] = 500  # long before the 56 days that end at day 140
    past = WalkForward(counts, np.full((140 - WARMUP + 1, HORIZON), 100.0))
    assert past.interval(140, CONFIG)[1].max() == 100
    counts[84:] = 104  # exactly these 56 days
    assert past.interval(140, CONFIG)[1].max() == 104


def test_the_oldest_day_that_counts_is_exactly_known() -> None:
    """28 days have 7 errors each. Two bad days are 14 of 196, more than the worst 5%, but one
    bad day is not. They are the oldest two days that count, or one day older."""
    config = CONFIG.model_copy(update={"calibration_days": 28, "coverage": 0.95})
    for first, limit in ((112, 500), (111, 100)):
        counts = np.full(140, 100.0)
        counts[first : first + 2] = 500
        past = WalkForward(counts, np.full((140 - WARMUP + 1, HORIZON), 100.0))
        assert past.interval(140, config)[1].max() == limit


def test_limits_are_whole_numbers_that_grow_with_the_root_of_the_forecast() -> None:
    row = np.array([400, 100, 25, 4, 1, 0.2, 0])
    counts = np.full(56, 100.0)
    counts[WARMUP:] = 120
    predicted = np.full((29, HORIZON), 100.0)
    predicted[-1] = row
    low, high = WalkForward(counts, predicted).interval(56, CONFIG)
    # An error of 20 at a forecast of 100 is twice the root.
    assert high.tolist() == [440, 120, 35, 8, 3, 3, 2]
    assert low.tolist() == [360, 80, 15, 0, 0, 0, 0]


@pytest.mark.parametrize("size", [0.05, 1, 20])
def test_intervals_contain_the_intended_share(size: float) -> None:
    inside = []
    for seed in range(12):
        counts = noisy(180, seed, size)
        past = walk_forward(counts, predict)
        for origin in range(60, 174, 8):
            low, high = past.interval(origin, CONFIG)
            actual = counts[origin + AHEAD]
            inside += list((actual >= low) & (actual <= high))
    # Small counts are above 90%, because limits are rounded away from the forecast.
    assert 0.88 <= np.mean(inside) <= (0.99 if size < 1 else 0.94)


# Error measures


def test_error_measures_by_hand() -> None:
    actual = np.array([10.0, 0.0, 20.0, 40.0])
    predicted = np.array([12.0, 3.0, 15.0, 40.0])
    limits = (np.array([10.0, 1.0, 10.0, 41.0]), np.array([14.0, 5.0, 20.0, 50.0]))
    errors = compare(actual, predicted, limits, naive=np.array([10.0, 4.0, 20.0, 44.0]))
    assert errors.metrics() == {
        "forecasts": 4,
        "zero_days": 1,
        "mae": 2.5,
        "rmse": round(((4 + 9 + 25) / 4) ** 0.5, 4),
        "mape": round((0.2 + 0.25 + 0) / 3, 4),  # the day without work is left out
        "wape": round(10 / 70, 4),
        "interval_coverage": 0.5,  # both limits belong to the interval
        "seasonal_naive_mae": 2.0,
    }
    assert total([errors, errors]).metrics() == (errors.metrics() or {}) | {
        "forecasts": 8, "zero_days": 2
    }  # fmt: skip


def test_percentages_do_not_exist_without_work() -> None:
    nothing = np.zeros(3)
    metrics = compare(nothing, nothing + 1, (nothing, nothing + 2), nothing).metrics()
    assert metrics is not None
    assert metrics["mape"] is None
    assert metrics["wape"] is None
    assert metrics["mae"] == 1
    assert Errors().metrics() is None
    single = np.ones(1)  # the smallest day with work still counts
    metrics = compare(single, single * 2, (single, single), single).metrics() or {}
    assert (metrics["mape"], metrics["zero_days"]) == (1, 0)


# One series, from its history to its stored rows


def test_a_series_needs_enough_history() -> None:
    short = forecast_series(history(noisy(55)), ALL, CONFIG)
    assert (short.history_days, short.days, short.errors.metrics()) == (55, [], None)

    enough = forecast_series(history(noisy(56)), ALL, CONFIG)
    last = FIRST + timedelta(days=55)
    assert [d.target_date for d in enough.days] == [last + timedelta(days=n) for n in range(1, 8)]
    assert enough.errors.metrics() is None  # nothing to compare with yet
    assert forecast_series(history(noisy(63)), ALL, CONFIG).errors.forecasts == 7


def test_days_before_a_place_opened_are_not_quiet_days() -> None:
    late = history(np.concatenate([np.zeros(100), noisy(60)]))
    alone = forecast_series(history(noisy(60)), ALL, CONFIG)
    found = forecast_series(late, ALL, CONFIG)
    assert found.history_days == 60
    assert [(d.predicted, d.lower, d.upper) for d in found.days] == [
        (d.predicted, d.lower, d.upper) for d in alone.days
    ]
    assert found.days[0].target_date == alone.days[0].target_date + timedelta(days=100)
    never = forecast_series(history(np.zeros(100)), ALL, CONFIG)
    assert (never.history_days, never.days) == (0, [])


def test_past_weeks_say_what_was_said_then() -> None:
    counts = noisy(120)
    today = forecast_series(history(counts), ALL, CONFIG)
    assert len(today.days) == 5 * 7
    assert len({d.target_date for d in today.days}) == 35
    for ago in range(1, 5):
        then = forecast_series(history(counts[: 120 - 7 * ago]), ALL, CONFIG)
        assert today.days[-7 * (ago + 1) : -7 * ago] == then.days[-7:]
    # With 70 days, only the forecasts of the last two weeks had enough history.
    assert len(forecast_series(history(counts[:70]), ALL, CONFIG).days) == 3 * 7


def test_accuracy_covers_every_past_forecast() -> None:
    counts = noisy(90)
    found = forecast_series(history(counts), ALL, CONFIG)
    absolute, naive, inside = [], [], []
    past = walk_forward(counts, predict)
    for origin in range(56, 90 - 7 + 1):
        actual = counts[origin : origin + 7]
        absolute += list(np.abs(predict(counts[:origin]) - actual))
        naive += list(np.abs(counts[origin - 7 : origin] - actual))
        low, high = past.interval(origin, CONFIG)
        inside += list((low <= actual) & (actual <= high))
    metrics = found.errors.metrics() or {}
    assert metrics["forecasts"] == 28 * 7
    assert metrics["mae"] == pytest.approx(np.mean(absolute), abs=1e-4)
    assert metrics["seasonal_naive_mae"] == pytest.approx(np.mean(naive), abs=1e-4)
    assert metrics["interval_coverage"] == pytest.approx(np.mean(inside), abs=1e-4)


def test_levels_add_up_their_series() -> None:
    one, two = Series(Measure.TESTS, 1), Series(Measure.TESTS, 2)
    data = replace(
        history(noisy(80), one),
        counts={one: noisy(80), two: noisy(80, 1), Series(Measure.TESTS, 3): np.zeros(80)},
    )
    forecasts = [forecast_series(data, series, CONFIG) for series in data.counts]
    metrics = by_level(forecasts)
    expected = (forecasts[0].errors + forecasts[1].errors).metrics() or {}
    assert metrics == {"tests": {"laboratory": {"series": 2, **expected}}, "samples": {}}


def test_every_scope_has_a_level() -> None:
    assert ALL.level is Level.TOTAL
    assert Series(Measure.TESTS, 1).level is Level.LABORATORY
    assert Series(Measure.TESTS, None, 1).level is Level.DEPARTMENT
    assert Series(Measure.TESTS, 1, 1).level is Level.LABORATORY_DEPARTMENT
    assert Series(Measure.TESTS, 1, 1, 1).level is Level.INSTRUMENT
    assert Series(Measure.TESTS, test_category="x").level is Level.TEST_CATEGORY
    assert Series(Measure.TESTS, 1, test_category="x").level is Level.LABORATORY_TEST_CATEGORY


def test_the_fingerprint_changes_with_any_count_or_day() -> None:
    counts = noisy(60)
    one = history(counts)
    again = History(one.first_day, one.last_day, {ALL: counts.copy()})
    assert fingerprint(one) == fingerprint(again)
    changed = counts.copy()
    changed[10] += 1
    others = [
        history(changed), history(counts, Series(Measure.SAMPLES)), history(counts[:-1]),
        replace(one, first_day=FIRST + timedelta(days=1), last_day=one.last_day + timedelta(1)),
    ]  # fmt: skip
    assert len({fingerprint(h) for h in [one, *others]}) == 5


def test_empty_days_are_counted() -> None:
    counts = noisy(60)
    counts[[20, 41]] = 0
    assert history(counts).empty_days == 2


# Settings


def test_settings_come_from_a_file_and_name_the_version(tmp_path: Path) -> None:
    file = tmp_path / "forecast.toml"
    file.write_text("half_life_days = 14")
    changed = load_config(file)
    assert changed.half_life_days == 14
    assert changed.coverage == load_config().coverage == 0.9
    assert version_of(changed) != version_of(CONFIG)
    assert version_of(CONFIG) == version_of(ForecastConfig())


@pytest.mark.parametrize(
    "text",
    ["half_life = 3", "half_life_days = 0", "coverage = 0.99", "min_history_days = 55",
     "pattern_weeks = 4\nhalf_life_days = 30"],
)  # fmt: skip
def test_impossible_settings_are_refused(tmp_path: Path, text: str) -> None:
    file = tmp_path / "forecast.toml"
    file.write_text(text)
    with pytest.raises(ValidationError):
        load_config(file)
