"""The scoring of anomaly detection: if the referee is wrong, every number after it is."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import anomaly_benchmark as benchmark
import numpy as np
import pytest
from anomaly_methods import METHODS, _mean, deviation, gather
from anomaly_scoring import (
    CAUSES,
    KINDS,
    Anomaly,
    Raised,
    Tally,
    alerts_of,
    judge,
    open_hours,
    read_answer_key,
    trouble,
)

from app.anomaly_detection.alerts import find_alerts, ready_from
from app.anomaly_detection.detectors import detect
from app.anomaly_detection.observations import NONE, Observations
from app.models.analysis import Category
from tests.test_detectors import CONFIG, DAY, START, during, laboratory, slowdown

PERIOD = (0, 10_000)


def anomaly(**changes: Any) -> Anomaly:
    base = Anomaly("A", "error_burst", 0, 1, start=100.0, end=110.0, size=50)
    return replace(base, **changes)


def alert(hour: int = 105, **changes: Any) -> Raised:
    return replace(Raised(Category.FAILURE_RATE, 0, 1, hour, hour + 3), **changes)


def counts(tally: Tally) -> tuple[int, int, int, int]:
    """Correct, false and repeated alerts, and anomalies found."""
    return (
        tally.correct.total(), tally.false.total(), tally.repeated.total(), len(tally.found)
    )  # fmt: skip


# The referee


@pytest.mark.parametrize(
    ("change", "correct"),
    [
        ({}, True),
        ({"hour": 100}, True),
        ({"hour": 99}, False),  # before it began
        ({"hour": 116}, True),  # six hours after its end
        ({"hour": 117}, False),
        ({"instrument": 0}, False),  # the wrong instrument
        ({"instrument": NONE}, True),  # the right department, no instrument named
        ({"department": 1}, False),
        ({"category": Category.WORKLOAD}, False),  # it cannot cause this
    ],
)
def test_an_alert_is_correct_only_for_the_right_place_time_and_cause(
    change: dict[str, Any], correct: bool
) -> None:
    result = judge([alert(**change)], [anomaly()], PERIOD)
    assert counts(result) == ((1, 0, 0, 1) if correct else (0, 1, 0, 0))


@pytest.mark.parametrize(("hour", "correct"), [(182, True), (183, False)])
def test_lasting_anomalies_may_be_found_three_days_later(hour: int, correct: bool) -> None:
    raised = alert(hour, category=Category.PERFORMANCE_DEGRADATION)
    result = judge([raised], [anomaly(kind="performance_degradation")], PERIOD)
    assert result.correct.total() == correct


def test_a_repeated_alert_is_neither_correct_nor_false() -> None:
    result = judge([alert(101), alert(108)], [anomaly()], PERIOD)
    assert counts(result) == (1, 0, 1, 1)
    assert result.precision == 1
    assert result.strict_precision == 0.5


def test_two_categories_can_both_be_right_about_one_anomaly() -> None:
    slow = anomaly(kind="processing_slowdown")
    alerts = [
        alert(104, category=Category.QUEUE_LENGTH, instrument=NONE),
        alert(102, category=Category.TURNAROUND_TIME),
    ]
    result = judge(alerts, [slow], PERIOD)
    assert counts(result) == (2, 0, 0, 1)
    assert result.found == {"A": 2}  # hours until the first of them


def test_one_alert_is_credited_to_one_anomaly() -> None:
    two = [anomaly(), anomaly(id="B", instrument=2)]
    result = judge([alert(instrument=NONE)], two, PERIOD)
    assert counts(result) == (1, 0, 0, 1)


def test_an_alert_for_an_anomaly_that_does_not_count_is_left_out() -> None:
    small = anomaly(size=9)
    assert counts(judge([alert()], [small], PERIOD, smallest=10)) == (0, 0, 0, 0)
    assert judge([alert()], [small], PERIOD, smallest=10).anomalies == {}
    assert counts(judge([alert()], [small], PERIOD, smallest=9)) == (1, 0, 0, 1)


def test_only_the_scoring_period_counts() -> None:
    before = anomaly(start=90.0, end=104.0)
    result = judge([alert(80), alert(95), alert(105), alert(200)], [before], (100, 150))
    # 80, 95 and 200 are outside. 105 is about an anomaly that began too early to count.
    assert counts(result) == (0, 0, 0, 0)
    assert result.anomalies == {}


def test_f1_combines_alerts_and_anomalies() -> None:
    anomalies = [anomaly(), anomaly(id="B", start=500, end=510)]
    result = judge([alert(), alert(300), alert(400), alert(450)], anomalies, PERIOD)
    assert result.precision == 0.25
    assert result.recall == 0.5
    assert result.f1 == pytest.approx(1 / 3)
    assert Tally().f1 == 0


def test_tallies_add_up_over_categories_without_counting_an_anomaly_twice() -> None:
    slow = [anomaly(kind="processing_slowdown"), anomaly(id="B", start=500, end=510)]
    queue = alert(108, category=Category.QUEUE_LENGTH, instrument=NONE)
    run = alert(103, category=Category.TURNAROUND_TIME)
    apart = judge([queue], slow, PERIOD) + judge([run], slow, PERIOD)
    assert apart == judge([queue, run], slow, PERIOD)
    assert apart == judge([run], slow, PERIOD) + judge([queue], slow, PERIOD)
    assert apart.found == {"A": 3}


def test_every_simulated_kind_can_be_found() -> None:
    source = Path(__file__).parents[2] / "simulation" / "labsim" / "episodes.py"
    listed = source.read_text().split("class Kind(StrEnum):")[1].split("@dataclass")[0]
    assert {line.split('"')[1] for line in listed.splitlines() if '"' in line} == set(KINDS)
    assert set(CAUSES) == set(Category)


def test_the_answer_key_is_placed_on_the_timeline(tmp_path: Path) -> None:
    data = laboratory(days=20)
    path = tmp_path / "episodes.csv"
    began = data.origin + timedelta(hours=30)
    path.write_text(
        "episode_id,kind,laboratory_id,department,instrument_id,started_at,ended_at,"
        "ramp,magnitude,records_affected\n"
        f"EP-1,error_burst,LAB-01,hematology,LAB-01-HEM-02,{began:%Y-%m-%dT%H:%M:%SZ},"
        f"{began + timedelta(hours=4.5):%Y-%m-%dT%H:%M:%SZ},false,0.2,12\n"
        f"EP-2,workload_spike,LAB-01,hematology,,{began:%Y-%m-%dT%H:%M:%SZ},"
        f"{began + timedelta(hours=5):%Y-%m-%dT%H:%M:%SZ},false,2.0,40\n"
    )
    assert read_answer_key(path, data, "7:") == [
        Anomaly("7:EP-1", "error_burst", 0, 1, 30.0, 34.5, 12),
        Anomaly("7:EP-2", "workload_spike", 0, NONE, 30.0, 35.0, 40),
    ]


# The methods


@pytest.fixture(scope="module")
def slow() -> Observations:
    return laboratory(slowdown)


def test_the_scored_alerts_are_the_ones_that_labflow_stores(slow: Observations) -> None:
    ready = ready_from(slow, CONFIG)
    scored = [a for signal in detect(slow, CONFIG) for a in alerts_of(signal, ready, slow)]
    stored = [(a.category, slow.origin + timedelta(hours=a.hour)) for a in scored]
    assert stored
    assert sorted(stored) == sorted((a.category, a.detected_at) for a in find_alerts(slow, CONFIG))


def test_an_alert_for_an_instrument_names_its_department(slow: Observations) -> None:
    signal = next(s for s in detect(slow, CONFIG) if s.category is Category.TURNAROUND_TIME)
    other = replace(slow.departments[0], department_id=2, department="immunology")
    two = replace(slow, departments=(other, *slow.departments), parent=np.array([1, 1]))
    found = alerts_of(signal, ready_from(slow, CONFIG), two)
    assert [(a.department, a.instrument) for a in found] == [(1, 0)]


def test_a_day_is_compared_with_earlier_days_of_its_type(slow: Observations) -> None:
    evidence = gather(slow, CONFIG, 28)
    days = np.arange(slow.hours) // DAY
    values = np.where(days % 7 >= 5, 50.0, 10.0 + days % 2 * 2)  # busier at weekends
    hour = 35 * DAY + 5  # a Monday, after four weeks of 10 and 12 in equal numbers
    values[hour - 1] = 20
    measure = np.concatenate([[0], values])[None]
    floor = 0.25 * measure[:, evidence.fit].std()
    score = deviation(measure, evidence, _mean)
    assert score[0, hour] == pytest.approx((20 - 11) / max(1, floor))
    assert abs(score[0, hour + 1]) <= 1


def test_rejections_are_measured_only_when_they_are_known(slow: Observations) -> None:
    data = replace(
        slow, rejected=np.array([500.5]), rejected_department=np.zeros(1, dtype=np.int64)
    )
    evidence = gather(data, CONFIG, 28)
    position = [s.category for s in evidence.signals].index(Category.REJECTION_RATE)
    seen = np.flatnonzero(evidence.measures[position][0])
    assert seen[0] == 501 + CONFIG.reporting_lag_hours


@pytest.mark.parametrize("method", METHODS)
def test_no_method_looks_ahead(slow: Observations, method: str) -> None:
    now = START + 4  # in the middle of the trouble
    fit_days = 28
    assert now > fit_days * DAY
    full = METHODS[method](gather(slow, CONFIG, fit_days))
    then = METHODS[method](gather(slow.known_at(now), CONFIG, fit_days))
    for a, b in zip(full, then, strict=True):
        assert a.category == b.category
        np.testing.assert_allclose(a.score[:, : now + 1], b.score, rtol=1e-9, err_msg=a.category)


@pytest.mark.parametrize("method", METHODS)
def test_every_method_notices_an_obvious_slowdown(slow: Observations, method: str) -> None:
    signals = METHODS[method](gather(slow, CONFIG, 28))
    (signal,) = [s for s in signals if s.category is Category.TURNAROUND_TIME]
    within = signal.score[0, START + 2 : START + 6].max()
    usual = np.delete(signal.score[0, 28 * DAY :], np.s_[START - 28 * DAY : START - 28 * DAY + 60])
    assert within > np.quantile(usual, 0.99)


def test_alternatives_change_nothing_but_the_score(slow: Observations) -> None:
    evidence = gather(slow, CONFIG, 28)
    for method in METHODS.values():
        for own, other in zip(evidence.signals, method(evidence), strict=True):
            assert other.effect is own.effect
            assert other.rule == own.rule
            assert (np.isneginf(other.score) == np.isneginf(own.score)).all()


# The evaluation


def test_open_and_troubled_hours(slow: Observations) -> None:
    signal = next(s for s in detect(slow, CONFIG) if s.category is Category.TURNAROUND_TIME)
    known = anomaly(kind="processing_slowdown", instrument=0, start=99.5, end=103.2)
    marked = trouble(signal, [known], slow, after=6)
    assert np.flatnonzero(marked[0]).tolist() == list(range(100, 110))
    assert not marked[1].any()
    assert not trouble(signal, [anomaly()], slow, 6).any()  # another kind
    opened = open_hours(signal, [Raised(Category.TURNAROUND_TIME, 0, 1, 50, 53)])
    assert np.flatnonzero(opened[1]).tolist() == [50, 51, 52]
    assert not opened[0].any()


def outcomes(alerts: dict[tuple[Category, float], list[Raised]]) -> benchmark.Examined:
    """One dataset with an anomaly of each kind, 70 days after the start."""
    known = [
        anomaly(id=kind, kind=kind, start=70 * DAY + 100.0 * i, end=70 * DAY + 100.0 * i + 10)
        for i, kind in enumerate(KINDS)
    ]
    return benchmark.Examined(
        anomalies=known,
        findable=set(KINDS),
        outcomes={
            ("m", c, t): benchmark.Outcome(alerts.get((c, t), []), 0, 1)
            for c in CAUSES
            for t in benchmark.THRESHOLDS
        },
        laboratories=1,
        hourly={},
    )


def test_thresholds_are_chosen_for_the_best_f1() -> None:
    begins = 70 * DAY + 100 * KINDS.index("error_burst")
    good, bad = alert(begins + 2), [alert(begins + 30 + i) for i in range(5)]
    failures = Category.FAILURE_RATE
    queue = alert(70 * DAY + 50, category=Category.QUEUE_LENGTH)
    dataset = outcomes({
        (failures, 4): [good],
        (failures, 3.5): [good, *bad],
        (Category.QUEUE_LENGTH, 4): [queue],  # only a false one
    })  # fmt: skip
    chosen = benchmark.choose_thresholds([dataset], "m")
    assert chosen[failures] == 4
    assert all(t == benchmark.OFF for c, t in chosen.items() if c != failures)


def test_thresholds_are_not_chosen_on_the_scoring_period() -> None:
    late = anomaly(start=130.0 * DAY, end=130.0 * DAY + 10)
    dataset = outcomes({(Category.FAILURE_RATE, 4): [alert(130 * DAY + 2)]})
    dataset.anomalies.append(late)
    assert set(benchmark.choose_thresholds([dataset], "m").values()) == {benchmark.OFF}


def test_the_periods_do_not_overlap() -> None:
    assert benchmark.CHOOSE[0] >= benchmark.FIT_DAYS * DAY
    assert benchmark.CHOOSE[1] <= benchmark.SCORE[0]


def test_the_interval_reflects_differences_between_datasets() -> None:
    same = [judge([alert()], [anomaly(), anomaly(id="B", start=900, end=910)], PERIOD)] * 4
    assert benchmark.interval(benchmark.resampled(same)) == pytest.approx([2 / 3, 2 / 3], abs=1e-3)
    mixed = [*same[:2], judge([], [anomaly()], PERIOD), judge([alert(300)], [anomaly()], PERIOD)]
    low, high = benchmark.interval(benchmark.resampled(mixed))
    assert low < total_f1(mixed) < high


def total_f1(tallies: list[Tally]) -> float:
    return benchmark.total(tallies).f1


def test_hindsight_separates_chance_from_trouble() -> None:
    """Failures are 1% here. A burst of a few is chance, and a burst of many is not."""

    def burst(count: int) -> Any:
        def change(c: dict[str, Any]) -> None:
            here = np.flatnonzero(during(c, 8, 0))
            c["failed"][here] = False
            c["failed"][here[:count]] = True

        return change

    known = anomaly(instrument=0, start=float(START), end=START + 8.0)
    assert benchmark.hindsight(laboratory(burst(1)), [known], CONFIG) == set()
    assert benchmark.hindsight(laboratory(burst(12)), [known], CONFIG) == {"A"}


def test_hindsight_for_workload_and_rejections() -> None:
    place = {"instrument": NONE, "start": float(START), "end": START + 8.0}
    spike = anomaly(kind="workload_spike", **place)
    surge = anomaly(kind="rejection_surge", **place)

    def more(c: dict[str, Any]) -> None:
        extra = np.flatnonzero(during(c, 9))
        for name in c.keys() - {"rejected"}:
            c[name] = np.concatenate([c[name], *[c[name][extra]] * 2])
        order = np.argsort(c["arrived"], kind="stable")
        for name in c.keys() - {"rejected"}:
            c[name] = c[name][order]

    def reject(c: dict[str, Any]) -> None:
        c["rejected"] = np.concatenate([c["rejected"], c["arrived"][during(c, 8)][::4]])

    quiet = laboratory()
    assert benchmark.hindsight(quiet, [spike, surge], CONFIG) == set()
    assert benchmark.hindsight(laboratory(more), [spike], CONFIG) == {"A"}
    assert benchmark.hindsight(laboratory(reject), [surge], CONFIG) == {"A"}


DAYS_OF_TROUBLE = (100, 150)  # one to choose thresholds on, one to score


@pytest.fixture(scope="module")
def half_a_year() -> Observations:
    def change(c: dict[str, Any]) -> None:
        for day in DAYS_OF_TROUBLE:
            begin = day * DAY + 9
            here = (c["arrived"] >= begin) & (c["arrived"] < begin + 6) & (c["instrument"] == 0)
            c["minutes"][here] *= 2

    return laboratory(change, days=180)


def truth(days: tuple[int, ...]) -> list[Anomaly]:
    return [
        anomaly(id=str(d), kind="processing_slowdown", instrument=0, start=d * DAY + 9.0,
                end=d * DAY + 15.0)
        for d in days
    ]  # fmt: skip


def test_from_observations_to_the_report(
    half_a_year: Observations, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(benchmark, "METHODS", {"statistical": METHODS["statistical"]})
    slowdowns = Category.TURNAROUND_TIME.value

    known = benchmark.examine(half_a_year, truth(DAYS_OF_TROUBLE), CONFIG)
    # Hours without a noticeable effect count as normal, however certain it is.
    score, _ = known.hourly["statistical", Category.TURNAROUND_TIME]
    assert (score == -30).mean() > 0.5
    results = benchmark.evaluate([known], CONFIG)
    for method in ("as_shipped", "statistical"):
        entry = results[method]
        # Only the slowdown of day 150 is scored.
        assert entry["by_kind"]["processing_slowdown"]["found_of"] == [1, 1]
        assert entry["by_category"][slowdowns]["correct_false_repeated"] == [1, 0, 0]
        assert entry["by_category"][slowdowns]["false_positive_rate"] == 0
        assert entry["at_least_10_records"]["recall"] == 1
        assert entry["f1_by_dataset"] == [entry["at_least_10_records"]["f1"]]
    assert results["as_shipped"]["by_category"][slowdowns]["threshold"] == 4.5
    delays = [r["by_kind"]["processing_slowdown"]["median_delay_hours"] for r in results.values()]
    # With one example to learn from, the chosen threshold is stricter, and so it takes longer.
    assert 0 < delays[0] <= 3
    assert delays[0] <= delays[1] <= 6
    assert results["statistical"]["by_category"][slowdowns]["pr_auc"] > 0.5
    assert results["statistical"]["f1_minus_as_shipped_interval"] == [0, 0]
    assert benchmark.limit([known])["all_sizes"]["findable_of"] == [1, 1]

    # The same alerts, with an answer key that knows nothing of day 150.
    unknown = benchmark.examine(half_a_year, truth(DAYS_OF_TROUBLE[:1]), CONFIG)
    entry = benchmark.evaluate([unknown], CONFIG)["as_shipped"]
    assert entry["by_category"][slowdowns]["correct_false_repeated"] == [0, 1, 0]
    assert entry["by_category"][slowdowns]["false_positive_rate"] > 0
    # One false alert in 60 days of one laboratory.
    others = sum(c["correct_false_repeated"][1] for c in entry["by_category"].values()) - 1
    weekly = entry["false_alerts_per_laboratory_and_week"]
    assert weekly == pytest.approx((1 + others) / (60 / 7), abs=1e-3)
