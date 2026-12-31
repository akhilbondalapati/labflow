"""The detectors on small made-up laboratories, where the right answer is obvious."""

from collections.abc import Callable
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError
from scipy import stats

from app.anomaly_detection.alerts import Alert, _spans, find_alerts
from app.anomaly_detection.config import DetectionConfig, load_config
from app.anomaly_detection.detectors import Signal, detect
from app.anomaly_detection.observations import NONE, Observations, Place
from app.anomaly_detection.statistics import per_hour, trailing, z_of_count, z_of_tail
from app.models.analysis import Category, Severity

MONDAY = datetime(2026, 1, 5, tzinfo=UTC)
DAY = 24
DAYS = 40
START = 30 * DAY + 9  # when the trouble starts: 09:00 on a Wednesday
CONFIG = DetectionConfig()

Change = Callable[[dict[str, Any]], None]


def laboratory(change: Change | None = None, days: int = DAYS, seed: int = 0) -> Observations:
    """One department with two instruments: 8 samples an hour from 6 to 18, 2 at other times."""
    rng = np.random.default_rng(seed)
    hours = np.arange(days * DAY)
    rate = np.where((hours % DAY >= 6) & (hours % DAY < 18), 8, 2)
    arrived = np.sort(np.repeat(hours, rate) + rng.random(rate.sum()))
    n = len(arrived)
    columns: dict[str, Any] = {
        "arrived": arrived,
        "instrument": np.arange(n) % 2,
        "test": rng.integers(0, 2, n),
        "wait": np.zeros(n),
        "minutes": 5 * rng.lognormal(0, 0.1, n),
        "failed": rng.random(n) < 0.01,
        "flagged": rng.random(n) < 0.05,
        "value": rng.lognormal(3, 0.1, n),
        "rejected": arrived[rng.random(n) < 0.02],
    }
    if change:
        change(columns)
    n = len(columns["arrived"])
    started = columns["arrived"] + columns["wait"]
    department = Place(1, 1, "LAB-01", "hematology")
    return Observations(
        origin=MONDAY,
        hours=days * DAY,
        departments=(department,),
        instruments=tuple(
            replace(department, instrument_id=i, instrument=f"LAB-01-HEM-0{i}") for i in (1, 2)
        ),
        parent=np.array([0, 0]),
        tests=("HGB", "WBC"),
        sample=np.arange(n),
        department=np.zeros(n, dtype=np.int64),
        instrument=columns["instrument"],
        test=columns["test"],
        arrived=columns["arrived"],
        started=started,
        ended=started + columns["minutes"] / 60,
        failed=columns["failed"],
        flagged=columns["flagged"] & ~columns["failed"],
        value=np.where(columns["failed"], np.nan, columns["value"]),
        rejected_department=np.zeros(len(columns["rejected"]), dtype=np.int64),
        rejected=columns["rejected"],
    ).known_at(days * DAY)


def during(c: dict[str, Any], hours: float, instrument: int | None = None) -> Any:
    here = (c["arrived"] >= START) & (c["arrived"] < START + hours)
    return here if instrument is None else here & (c["instrument"] == instrument)


def ramp(c: dict[str, Any], days: int, instrument: int) -> Any:
    progress = (c["arrived"] - START) / (days * DAY)
    return np.where(during(c, days * DAY, instrument), progress, 0)


def slowdown(c: dict[str, Any]) -> None:
    c["minutes"][during(c, 6, 0)] *= 2


def degradation(c: dict[str, Any]) -> None:
    c["minutes"] *= 1 + 0.6 * ramp(c, 8, 0)


def outage(c: dict[str, Any]) -> None:
    c["instrument"][during(c, 5)] = 1


def failures(c: dict[str, Any]) -> None:
    c["failed"][np.flatnonzero(during(c, 6, 0))[::3]] = True


def rejections(c: dict[str, Any]) -> None:
    c["rejected"] = np.concatenate([c["rejected"], c["arrived"][during(c, 6)][::4]])


def rush(c: dict[str, Any]) -> None:
    extra = np.flatnonzero(during(c, 5)).repeat(2)
    for name in c.keys() - {"rejected"}:
        c[name] = np.concatenate([c[name], c[name][extra]])


def queue(c: dict[str, Any]) -> None:
    c["wait"][during(c, 6)] = 2.5


def drift(c: dict[str, Any]) -> None:
    c["value"] *= 1 + 0.2 * ramp(c, 9, 1)
    c["flagged"] |= np.random.default_rng(1).random(len(c["flagged"])) < ramp(c, 9, 1)


def bad_batch(c: dict[str, Any]) -> None:
    here = during(c, 9 * DAY)
    c["value"][here] *= 0.92
    c["flagged"] |= here & (np.random.default_rng(1).random(len(here)) < 0.5)


# The anomaly, its category, the instrument, and the most hours it may take to notice it.
CASES = [
    (slowdown, Category.TURNAROUND_TIME, "LAB-01-HEM-01", 3),
    (degradation, Category.PERFORMANCE_DEGRADATION, "LAB-01-HEM-01", 4 * DAY),
    (outage, Category.INSTRUMENT_OUTAGE, "LAB-01-HEM-01", 3),
    (failures, Category.FAILURE_RATE, "LAB-01-HEM-01", 5),
    (rejections, Category.REJECTION_RATE, None, 9),
    (rush, Category.WORKLOAD, None, 5),
    (queue, Category.QUEUE_LENGTH, None, 4),
    (drift, Category.MEASUREMENT_SHIFT, "LAB-01-HEM-02", 5 * DAY),
    (bad_batch, Category.MEASUREMENT_SHIFT, None, 2 * DAY),
]


@pytest.mark.parametrize(("change", "category", "instrument", "patience"), CASES)
def test_each_anomaly_is_found_once_in_the_right_place(
    change: Change, category: Category, instrument: str | None, patience: int
) -> None:
    alerts = find_alerts(laboratory(change), CONFIG)
    (alert,) = [a for a in alerts if a.category is category]
    assert alert.place.instrument == instrument
    delay = alert.detected_at - (MONDAY + timedelta(hours=START))
    assert timedelta(0) < delay <= timedelta(hours=patience)
    assert alert.score >= getattr(CONFIG, category.value).threshold
    assert alert.window_start < alert.window_end <= alert.detected_at
    assert alert.observed > alert.expected
    assert (instrument or "LAB-01 hematology") in alert.evidence["summary"]


@pytest.mark.parametrize("seed", range(3))
def test_ordinary_days_raise_no_alert(seed: int) -> None:
    assert find_alerts(laboratory(days=90, seed=seed), CONFIG) == []


def test_a_sudden_slowdown_is_not_a_degradation_and_the_reverse() -> None:
    sudden = {a.category for a in find_alerts(laboratory(slowdown), CONFIG)}
    gradual = {a.category for a in find_alerts(laboratory(degradation), CONFIG)}
    assert (sudden, gradual) == ({Category.TURNAROUND_TIME}, {Category.PERFORMANCE_DEGRADATION})


def test_the_explanations_give_the_numbers() -> None:
    def summary(change: Change, category: Category) -> str:
        found = [a for a in find_alerts(laboratory(change), CONFIG) if a.category is category]
        return str(found[0].evidence["summary"])

    # Found while the window still held some normal tests, so the peak comes later.
    (slow,) = find_alerts(laboratory(slowdown), CONFIG)
    assert "suddenly take 7 minutes instead of 5, measured on 8 tests" in slow.evidence["summary"]
    assert slow.evidence["peak"]["observed"] == pytest.approx(10, abs=0.5)
    assert "lower than before" in summary(bad_batch, Category.MEASUREMENT_SHIFT)
    assert "Every instrument is affected" in summary(bad_batch, Category.MEASUREMENT_SHIFT)
    # A drift starts small. Its direction is not certain yet, so none is claimed.
    assert "than before" not in summary(drift, Category.MEASUREMENT_SHIFT)


def found(alerts: list[Alert]) -> list[dict[str, Any]]:
    """What an alert said when it was raised, without what was added while it lasted."""
    later = {"resolved_at", "severity", "evidence", "series"}
    return [
        {f.name: getattr(a, f.name) for f in fields(a) if f.name not in later}
        | {"evidence": {k: v for k, v in a.evidence.items() if k != "peak"}}
        for a in alerts
    ]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case[0].__name__)
def test_no_alert_uses_data_from_after_its_detection(case: Any) -> None:
    """Hides everything after some hour. All alerts up to that hour must stay exactly the same."""
    data = laboratory(case[0])
    everything = find_alerts(data, CONFIG)
    assert everything
    moments = {int((a.detected_at - MONDAY).total_seconds() // 3600) for a in everything}
    for hour in sorted(moments | {START + 1, START + 7, START + 30, START + 100}):
        then = find_alerts(data.known_at(hour), CONFIG)
        now = [a for a in everything if a.detected_at <= data.at(hour)]
        assert found(then) == found(now)
        # The series behind it only grows. Nothing in it is corrected with hindsight.
        for early, late in zip(then, now, strict=True):
            assert early.series["start"] == late.series["start"]
            for name in ("observed", "expected", "score"):
                assert late.series[name][: len(early.series[name])] == early.series[name]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case[0].__name__)
def test_the_series_shows_what_the_alert_said(case: Any) -> None:
    data = laboratory(case[0])
    for alert in find_alerts(data, CONFIG):
        start = datetime.fromisoformat(alert.series["start"])
        assert start == max(MONDAY, alert.detected_at - timedelta(days=7))
        here = int((alert.detected_at - start).total_seconds() // 3600)
        for name in ("observed", "expected", "score"):
            assert alert.series[name][here] == getattr(alert, name)
        last = start + timedelta(hours=len(alert.series["score"]) - 1)
        end = alert.resolved_at or data.at(data.hours)
        assert last == min(end + timedelta(days=1), data.at(data.hours))
        # The first hour with a sufficient score and effect is the alert.
        threshold = getattr(CONFIG, alert.category).threshold
        assert alert.series["score"][here] >= threshold


def test_the_series_has_gaps_where_nothing_was_measured() -> None:
    def idle_then_slow(c: dict[str, Any]) -> None:
        slowdown(c)
        c["instrument"][(c["arrived"] >= START - 50) & (c["arrived"] < START - 40)] = 1

    alerts = find_alerts(laboratory(idle_then_slow), CONFIG)
    (series,) = [a.series for a in alerts if a.category is Category.TURNAROUND_TIME]
    first = START - 7 * DAY  # about: the alert came up to three hours later
    missing = [hour + first for hour, value in enumerate(series["observed"]) if value is None]
    assert 5 <= len(missing) <= 10
    assert START - 50 <= min(missing) <= max(missing) < START - 38
    for hour in missing:
        assert series["expected"][hour - first] is None
    assert 0 not in series["observed"]


def test_no_score_uses_data_from_after_its_hour() -> None:
    """Stricter than the test above, because it also covers scores that raise no alert."""

    def everything(c: dict[str, Any]) -> None:
        for change in (slowdown, failures, rejections, rush, queue, drift):
            change(c)

    data = laboratory(everything)
    full = detect(data, CONFIG)
    for hour in (START + 3, START + 20, START + 77):
        for now, later in zip(detect(data.known_at(hour), CONFIG), full, strict=True):
            for name in ("score", "observed", "expected", "effect"):
                np.testing.assert_allclose(
                    getattr(now, name), getattr(later, name)[:, : hour + 1], atol=1e-9,
                    err_msg=f"{now.category} {name} at {hour}",
                )  # fmt: skip


def test_known_at_hides_how_a_running_test_will_end() -> None:
    def one_long_test(c: dict[str, Any]) -> None:
        c["minutes"][0], c["failed"][0], c["flagged"][1] = 600, True, True

    data = laboratory(one_long_test)
    early = data.known_at(2)
    assert np.isnan(early.ended[0])
    assert np.isnan(early.value[0])
    assert not early.failed[0]
    assert early.instrument[0] == data.instrument[0]
    waiting = replace(data, started=data.started + 5).known_at(2)
    assert (waiting.instrument == NONE).all()


def test_an_alert_is_active_until_things_are_normal_again() -> None:
    data = laboratory(outage)
    (active,) = find_alerts(data.known_at(START + 4), CONFIG)
    assert active.resolved_at is None
    (over,) = find_alerts(data, CONFIG)
    assert over.resolved_at is not None
    assert timedelta(hours=5) <= over.resolved_at - data.at(START) <= timedelta(hours=7)
    # It grew worse after it was found, and both moments are kept.
    assert (active.severity, over.severity) == (Severity.MEDIUM, Severity.MEDIUM)
    assert over.evidence["peak"]["observed"] > over.observed == active.observed


def test_a_long_anomaly_does_not_become_the_new_normal() -> None:
    def shift(c: dict[str, Any]) -> None:
        here = (c["arrived"] > 20 * DAY) & (c["arrived"] < 30 * DAY)
        c["failed"] |= here & (np.arange(len(here)) % 2 == 0)

    data = laboratory(shift)
    (signal,) = [s for s in detect(data, CONFIG) if s.category is Category.FAILURE_RATE]
    assert signal.expected[:, 32 * DAY].max() < 0.03  # the plain average would be 0.2


def signal_of(category: Category, change: Change | None = None) -> Signal:
    return next(s for s in detect(laboratory(change), CONFIG) if s.category is category)


def test_an_anomaly_does_not_raise_its_own_baseline_on_the_first_day() -> None:
    calm, trouble = signal_of(Category.FAILURE_RATE), signal_of(Category.FAILURE_RATE, failures)
    until = START + DAY - 1
    assert trouble.observed[0, START + 5] > 5 * calm.observed[0, START + 5]
    np.testing.assert_array_equal(trouble.expected[:, :until], calm.expected[:, :until])


def test_a_busy_day_is_not_expected_again_a_week_later() -> None:
    def crowd(c: dict[str, Any]) -> None:
        rush(c)
        rush(c)

    calm, busy = signal_of(Category.WORKLOAD), signal_of(Category.WORKLOAD, crowd)
    week_later = START + 7 * DAY + 5
    assert busy.observed[0, START + 5] > 5 * calm.observed[0, START + 5]
    assert busy.expected[0, week_later] == pytest.approx(calm.expected[0, week_later], rel=0.3)


def test_one_slow_day_is_not_a_degradation() -> None:
    def slow_day(c: dict[str, Any]) -> None:
        whole_day = (c["arrived"] >= 30 * DAY) & (c["arrived"] < 31 * DAY)
        c["minutes"][whole_day & (c["instrument"] == 0)] *= 1.4

    alerts = find_alerts(laboratory(slow_day), CONFIG)
    assert {a.category for a in alerts} == {Category.TURNAROUND_TIME}


def test_a_sudden_slowdown_is_measured_against_the_last_days() -> None:
    """After a week of getting slower, "suddenly 1.5 times as slow" would be wrong."""
    assert signal_of(Category.PERFORMANCE_DEGRADATION, degradation).effect.max() > 1.4
    sudden = signal_of(Category.TURNAROUND_TIME, degradation)
    # In its last days it is about 1.5 times as slow as normal, but hardly slower than yesterday.
    last_days = slice(START + 6 * DAY, START + 8 * DAY)
    assert np.median(sudden.effect[0, last_days]) < 1.2


def test_recent_rejections_are_left_out_because_they_are_not_known_yet() -> None:
    (alert,) = find_alerts(laboratory(rejections), CONFIG)
    assert alert.detected_at - alert.window_end == timedelta(hours=CONFIG.reporting_lag_hours)


def test_a_score_around_the_threshold_raises_one_alert() -> None:
    def alerts(scores: list[float]) -> list[tuple[int, int | None]]:
        signal = signal_of(Category.WORKLOAD)
        signal.score = np.array([scores + [0.0] * 20])
        signal.effect = np.full_like(signal.score, 9.0)
        return [(int(found[0]), end) for found, end in _spans(signal, 0, 0)]

    assert alerts([0, 5, *[3] * 9, 5, 0]) == [(1, 12)]  # 3 is enough to stay, but not to start
    assert alerts([0, 5, *[1] * 9, 5, 0]) == [(1, 2), (11, 12)]
    assert alerts([0, *[3] * 9, 0]) == []


def test_nothing_is_reported_before_there_is_something_to_compare_with() -> None:
    def early(c: dict[str, Any]) -> None:
        c["minutes"][c["arrived"] > 10 * DAY] *= 3

    data = laboratory(early, days=16)
    assert find_alerts(data.known_at(14 * DAY), CONFIG) == []
    assert find_alerts(data, CONFIG)


def test_a_new_instrument_needs_its_own_past_first() -> None:
    def second_instrument_from_day_20(c: dict[str, Any]) -> None:
        c["instrument"][c["arrived"] < 20 * DAY] = 0
        c["minutes"][c["instrument"] == 1] *= 1.5  # slower, but always like that

    assert find_alerts(laboratory(second_instrument_from_day_20, days=60), CONFIG) == []


@pytest.mark.parametrize("hours", [0, 1, 24, 72, 200])
def test_very_little_data_is_no_problem(hours: int) -> None:
    assert find_alerts(laboratory(days=9).known_at(hours), CONFIG) == []


# Statistics


def test_events_on_the_hour_belong_to_the_hour_before() -> None:
    times = np.array([0.0, 0.5, 1.0, 1.001, np.nan, 9.0])
    counts = per_hour(times, np.zeros(6, dtype=np.int64), 1, 3)
    assert counts.tolist() == [[1, 2, 1, 0]]


def test_trailing_sums() -> None:
    hourly = np.array([[1.0, 2, 3, 4, 5]])
    assert trailing(hourly, 2).tolist() == [[1, 3, 5, 7, 9]]
    assert trailing(hourly, 2, skip=2).tolist() == [[0, 0, 1, 3, 5]]


def test_scores_agree_with_scipy() -> None:
    count, trials = np.array([0.0, 1, 5, 9, 10]), np.array([10.0, 10, 40, 10, 10])
    expected = stats.norm.isf(stats.binom.sf(count - 1, trials, 0.05))[1:]
    scores = z_of_count(count, trials, np.full(5, 0.05))
    np.testing.assert_allclose(scores[1:], expected, rtol=1e-9)
    assert scores[0] < 0
    assert z_of_tail(np.array([0.0])) == pytest.approx(30)


# Settings


def test_a_file_can_change_single_thresholds(tmp_path: Path) -> None:
    file = tmp_path / "detection.toml"
    file.write_text("warmup_days = 21\n[workload]\nthreshold = 5\n")
    config = load_config(file)
    assert (config.warmup_days, config.workload.threshold) == (21, 5)
    assert config.workload.least_effect == CONFIG.workload.least_effect
    assert load_config() == CONFIG


@pytest.mark.parametrize(
    "text",
    ["tresholds = 1", "[workload]\ntreshold = 5", "[workload]\nmedium = 99", "warmup_days = 60"],
)
def test_impossible_settings_are_refused(tmp_path: Path, text: str) -> None:
    file = tmp_path / "detection.toml"
    file.write_text(text)
    with pytest.raises(ValidationError):
        load_config(file)


def test_a_higher_threshold_silences_an_alert() -> None:
    strict = CONFIG.workload.model_copy(update={"threshold": 29.0})
    config = CONFIG.model_copy(update={"workload": strict})
    assert find_alerts(laboratory(rush), CONFIG)
    assert not [a for a in find_alerts(laboratory(rush), config) if a.category == "workload"]
