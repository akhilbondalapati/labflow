"""The laboratory behaves physically: demand, queues, capacity and measurements."""

from dataclasses import fields
from itertools import pairwise

import numpy as np
import pytest

from labsim.catalog import DEPARTMENTS, TESTS
from labsim.config import load_config
from labsim.episodes import DAY, HOUR, SHAPES, Episode, Kind, plan_batches, plan_episodes, strength
from labsim.simulate import (
    COMPLETED,
    FAILED,
    IN_PROGRESS,
    QUEUED,
    Records,
    Simulation,
    run_queue,
    simulate,
)
from tests.conftest import OPERATIONAL, only

MINUTES = np.array([t.minutes for t in TESTS])
MEDIANS = np.array([t.median for t in TESTS])
SPREADS = np.array([t.spread for t in TESTS])


@pytest.fixture(scope="module")
def ordinary() -> Simulation:
    return simulate(only())


def test_default_has_100k_records_in_every_department(default_simulation: Simulation) -> None:
    records = default_simulation.records
    assert len(records) >= 100_000
    assert np.all(np.bincount(records.department, minlength=len(DEPARTMENTS)) > 5_000)
    assert set(records.test) == set(range(len(TESTS)))


def test_events_happen_in_order(default_simulation: Simulation) -> None:
    r = default_simulation.records
    ran = r.completed >= 0
    assert np.all(r.collected < r.arrived)
    assert np.all(r.arrived[ran] <= r.started[ran])
    assert np.all(r.started[ran] < r.completed[ran])


def test_no_instrument_exceeds_its_capacity(default_simulation: Simulation) -> None:
    r = default_simulation.records
    for laboratory in range(default_simulation.config.laboratories):
        for index, department in enumerate(DEPARTMENTS):
            for instrument in range(department.instruments):
                used = (
                    (r.laboratory == laboratory)
                    & (r.department == index)
                    & (r.instrument == instrument)
                    & (r.completed >= 0)
                )
                times = np.concatenate([r.started[used], r.completed[used]])
                change = np.repeat([1, -1], used.sum())
                # At equal times a finishing run frees its channel first.
                running = np.cumsum(change[np.lexsort((change, times))])
                assert running.max() == department.channels


def test_queue_is_first_come_first_served_and_never_idles() -> None:
    rng = np.random.default_rng(0)
    arrived = np.sort(rng.integers(0, 50_000, 400))
    down = [[(10_000, 14_000)], [(30_000, 31_000)]]
    started, completed, used = run_queue(
        arrived, rng.uniform(60, 900, 400), [0, 0, 1], down, [[], []]
    )
    assert np.all(np.diff(started) >= 0)
    assert np.any(started > arrived)
    for instrument, windows in enumerate(down):
        for begin, end in windows:
            mine = started[used == instrument]
            assert not np.any((mine >= begin) & (mine < end))
    # Just before a test that waited could start, no available channel was free.
    for i in np.flatnonzero(started > arrived):
        now = started[i] - 1
        for instrument, channels in ((0, 2), (1, 1)):
            available = not any(b <= now < e for b, e in down[instrument])
            busy = np.sum((used == instrument) & (started <= now) & (completed > now))
            assert not available or busy == channels


def test_demand_follows_the_daily_and_weekly_pattern(ordinary: Simulation) -> None:
    r, config = ordinary.records, ordinary.config
    _, first = np.unique(r.sample, return_index=True)
    collected = r.collected[first]
    hourly = np.bincount(collected // HOUR % 24, minlength=24)
    assert hourly.argmax() in (7, 8, 9)
    assert hourly[7:11].sum() > 10 * hourly[0:4].sum()

    weekday = (config.start.weekday() + np.arange(config.days)) % 7
    daily = np.bincount(collected // DAY, minlength=config.days)
    typical = daily[weekday < 5].mean()
    assert daily[weekday == 5].mean() / typical == pytest.approx(0.50, abs=0.04)
    assert daily[weekday == 6].mean() / typical == pytest.approx(0.35, abs=0.04)
    assert typical / config.laboratories == pytest.approx(150, rel=0.06)


def test_ordinary_results_match_the_catalog(ordinary: Simulation) -> None:
    r = ordinary.records
    done = r.status == COMPLETED
    for index in range(len(TESTS)):
        logs = np.log(r.value[done & (r.test == index)] / MEDIANS[index])
        spread = np.hypot(SPREADS[index], 0.02)
        assert abs(np.median(logs)) < 6 * spread / np.sqrt(len(logs)) + 0.01
        assert logs.std() == pytest.approx(spread, rel=0.12)
    assert np.mean(r.status == FAILED) == pytest.approx(0.008, abs=0.001)
    # Two-sided 2 SD and 3 SD limits, slightly widened by ordinary batch variation.
    assert np.mean(r.qc[done] > 0) == pytest.approx(0.05, abs=0.015)


def test_unfinished_records_reveal_only_what_is_known() -> None:
    """With far too much demand, a backlog remains when the period ends."""
    r = simulate(only(days=3, workload={"samples_per_weekday": 900})).records
    queued, running = r.status == QUEUED, r.status == IN_PROGRESS
    assert queued.sum() > 100
    assert running.sum() > 0
    for name in ("started", "completed", "instrument", "batch", "qc", "instrument_status"):
        assert np.all(getattr(r, name)[queued] == -1)
    assert np.all(r.started[running] >= 0)
    assert np.all(r.completed[running] == -1)
    assert np.all(np.isnan(r.value[r.status != COMPLETED]))


def test_operating_parameters_change_the_outcome() -> None:
    def wait(**operations: object) -> float:
        r = simulate(only(days=60, operations=operations)).records
        return float((r.started - r.arrived)[r.started >= 0].mean())

    assert wait(channel_multiplier=2) < 0.5 * wait()
    assert wait(maintenance_minutes=600) > wait() > wait(maintenance_minutes=0)


def test_turning_anomalies_off_keeps_the_same_ordinary_workload() -> None:
    with_episodes = simulate(load_config(None, days=60, episodes={"workload_spike": 0})).records
    without = simulate(only(days=60)).records
    for name in ("laboratory", "department", "test", "sample", "collected", "arrived"):
        assert np.array_equal(getattr(with_episodes, name), getattr(without, name))


# Episodes


@pytest.mark.parametrize("seed", range(5))
def test_episode_plan_is_balanced_and_never_overlaps(seed: int) -> None:
    config = load_config(None, seed=seed)
    episodes = plan_episodes(config, plan_batches(config))
    horizon = config.days * DAY
    for kind in Kind:
        starts = [e.start for e in episodes if e.kind is kind]
        assert len(starts) == round(getattr(config.episodes, kind.value) * 18)
        assert min(starts) < horizon / 2 < max(starts)
    by_place: dict[tuple[int, int], list[Episode]] = {}
    for e in episodes:
        assert 0 <= e.start < e.end <= horizon
        assert SHAPES[e.kind].magnitude[0] <= abs(e.magnitude) <= SHAPES[e.kind].magnitude[1]
        by_place.setdefault((e.laboratory, e.department), []).append(e)
    for group in by_place.values():
        for before, after in pairwise(group):
            assert after.start - before.end >= DAY


def test_prevalence_scales_the_number_of_episodes() -> None:
    counts = [
        len(simulate(load_config(None, episodes={"prevalence": p})).episodes) for p in (0, 0.5, 1)
    ]
    assert counts[0] == 0
    assert counts[1] == pytest.approx(counts[2] / 2, rel=0.1)


def test_impossible_plans_fail_with_advice() -> None:
    with pytest.raises(ValueError, match="simulate a longer period"):
        simulate(only("measurement_drift", rate=10, days=4))


def inside(r: Records, e: Episode, moment: np.ndarray) -> np.ndarray:
    """Records of the affected place and time, worked out without using the labels."""
    here = (r.laboratory == e.laboratory) & (r.department == e.department)
    if e.instrument is not None:
        here &= r.instrument == e.instrument
    return np.asarray(here & (moment >= e.start) & (moment < e.end))


def test_spike_multiplies_demand(ordinary: Simulation) -> None:
    spiked = simulate(only("workload_spike"))
    assert len(spiked.episodes) == 36
    observed = expected = 0.0
    for e in spiked.episodes:
        base = inside(ordinary.records, e, ordinary.records.collected).sum()
        observed += inside(spiked.records, e, spiked.records.collected).sum()
        expected += base * e.magnitude
    assert observed == pytest.approx(expected, rel=0.1)


@pytest.mark.parametrize("kind", ["processing_slowdown", "performance_degradation"])
def test_slow_instruments_take_longer(kind: str) -> None:
    s = simulate(only(kind, rate=1.0))
    r = s.records
    ran = r.completed >= 0
    pace = np.where(ran, (r.completed - r.started) / (MINUTES[r.test] * 60), np.nan)
    ratios = []
    for e in s.episodes:
        rows = inside(r, e, r.started) & ran
        ratios.append(pace[rows] / (1 + (e.magnitude - 1) * strength(e, r.started[rows])))
    # Dividing by the intended effect must leave ordinary run times.
    assert np.median(np.concatenate(ratios)) == pytest.approx(1.0, abs=0.03)
    assert np.nanmedian(pace[r.episode >= 0]) > 1.15 * np.nanmedian(pace[r.episode < 0])


def test_nothing_starts_during_an_outage_and_waits_grow(ordinary: Simulation) -> None:
    s = simulate(only("instrument_outage"))
    waits: list[float] = []
    usual: list[float] = []
    for e in s.episodes:
        assert inside(s.records, e, s.records.started).sum() == 0
        for r, target in ((s.records, waits), (ordinary.records, usual)):
            rows = (r.laboratory == e.laboratory) & (r.department == e.department)
            rows &= (r.arrived >= e.start) & (r.arrived < e.end) & (r.started >= 0)
            target.extend((r.started - r.arrived)[rows])
    assert np.mean(waits) > 3 * np.mean(usual)


def test_error_burst_raises_failures() -> None:
    s = simulate(only("error_burst"))
    r = s.records
    expected = observed = 0.0
    for e in s.episodes:
        rows = inside(r, e, r.started)
        observed += (r.status[rows] == FAILED).sum()
        expected += rows.sum() * (e.magnitude + 0.008)
    assert observed == pytest.approx(expected, rel=0.2)
    assert np.all((r.instrument_status == 2) == (r.status == FAILED))


@pytest.mark.parametrize("kind", ["measurement_drift", "reagent_shift"])
def test_bias_moves_results_and_quality_control(kind: str) -> None:
    s = simulate(only(kind, rate=1.0))
    r = s.records
    residual = []
    for e in s.episodes:
        rows = inside(r, e, r.started) & (r.status == COMPLETED)
        expected = np.log(1 + e.magnitude * strength(e, r.started[rows]))
        residual.append((np.log(r.value[rows] / MEDIANS[r.test[rows]]) - expected)
                        / SPREADS[r.test[rows]])  # fmt: skip
    assert np.mean(np.concatenate(residual)) == pytest.approx(0, abs=0.06)
    done = r.status == COMPLETED
    flagged = r.qc[done] > 0
    assert flagged[r.episode[done] >= 0].mean() > 3 * flagged[r.episode[done] < 0].mean()


@pytest.mark.parametrize("kind", OPERATIONAL)
def test_labels_point_at_the_affected_place_and_time(kind: str) -> None:
    s = simulate(only(kind, rate=1.0, days=90))
    assert s.episodes
    r = s.records
    assert np.all(r.episode < len(s.episodes))
    for index, e in enumerate(s.episodes):
        rows = r.take(r.episode == index)
        assert set(rows.laboratory) <= {e.laboratory}
        assert set(rows.department) <= {e.department}
        assert np.all((rows.collected < e.end) & (np.abs(rows.completed) >= 1))
        assert np.all(np.maximum(rows.completed, rows.arrived) >= e.start)


def test_records_cover_every_field() -> None:
    r = simulate(only(days=2)).records
    assert {len(getattr(r, f.name)) for f in fields(Records)} == {len(r)}
