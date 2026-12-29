# Anomaly detection

LabFlow looks at every hour of the stored data and reports what is unusual for that place and
time, with the numbers behind it.

```bash
make detect
```

> LAB-01-CHE-01 has not started a test for 1.2 hours, while 15 tests started on the department's
> other instruments.

Alerts are stored and served by [`/api/v1/anomalies`](API.md). Everything runs on synthetic data
and says nothing about how well it would work in a real laboratory.

## What it looks for

| Category | Question | Compared with | Method |
|---|---|---|---|
| `workload` | Do too many samples arrive? | The same weekday and hour of the last 4 weeks | Rolling mean, with a negative binomial tail |
| `queue_length` | Are too many tests waiting? | The same time of day in the last 4 weeks | Interquartile range |
| `turnaround_time` | Did an instrument suddenly become slower? | The same instrument and test, and the last day and a half | Median absolute deviation |
| `performance_degradation` | Has it been slower for two full days? | The same instrument and test | Median absolute deviation of daily medians |
| `failure_rate` | Do too many tests fail? | The same instrument | Exact binomial tail |
| `rejection_rate` | Are too many rows rejected? | The same department | Exact binomial tail |
| `measurement_shift` | Does quality control warn more often? | The same instrument, or the whole department | Exact binomial tail |
| `instrument_outage` | Has an instrument stopped, while others work? | How starts usually alternate | Geometric tail |

Long turnaround has two causes, so there are two detectors: `queue_length` covers the waiting and
`turnaround_time` the test itself.

## When an alert is raised

Two conditions must hold:

1. **It is not chance.** Every score is on one scale: standard deviations above normal. Most
   detectors need 4, which random variation exceeds about once in 30,000 checks.
2. **It matters.** With enough data even a 2% change is certain, but nobody would act on it. Each
   detector has a smallest effect worth reporting.

Severity depends only on the effect. A clear but small change is `low`.

An alert stays open while the score is above half its threshold. It is closed after 6 quiet
hours, or 48 for the two lasting kinds. A score that moves around the threshold therefore raises
one alert instead of many.

All of this can be changed in a TOML file.
[config.py](../backend/app/anomaly_detection/config.py) lists every setting:

```toml
[failure_rate]
threshold = 5.0
```

```bash
cd backend && uv run --env-file ../.env python -m app.anomaly_detection --config my.toml
```

Other settings count as another model version. The API shows the version that ran last.

## Baselines that resist the anomalies

A baseline from recent weeks contains earlier anomalies. The first version used plain averages and
missed a later drift completely, because a previous one had raised the "usual" warning rate to
71%. Now:

- **Rates** are the median of seven blocks of four days. A bad week changes few of the blocks.
- **Low-volume instruments** borrow from the others. Without a single failure in four weeks, the
  best estimate of the rate is not zero.
- **Run times** use medians.
- **Busy days** count as ordinary ones in later workload baselines.
- **New places** raise no alert in their first 14 days.

## No looking ahead

A detector may only use what was known at that hour. The end of a test, its failure and its result
are known when it ends, not when it starts. Rejected rows are dated by arrival but sent later, so
the last 3 hours are left out of the rejection rate.

Tests hide everything after an hour and run the detectors again. Every score up to that hour must
be the same as with the full data. The answer key of the simulator is never read by the
application, which cannot import the simulator either ([ADR 0004](adr/0004-separate-simulator.md)).

There is one exception. About 1% of rows are delivered up to 36 hours late, and the database does
not store when a row was delivered. On past data, detection sees those rows earlier than it would
have.

## What is stored

What an alert said when it was raised never changes. While the anomaly lasts, only `severity`,
`resolved_at` and `peak`, the strongest hour, are updated. Running detection again adds only new
alerts. An open alert that the data no longer supports is closed, not deleted.

Detection reads everything each time. That takes 1.2 seconds for 183,000 tests. A million tests
take 7.5 seconds and 0.9 GB of memory.

## What is known about its quality so far

**This is not the evaluation.** The thresholds were chosen on these four datasets (seeds 1 to 4),
so the numbers are too favourable:

| | |
|---|---|
| Alerts that point to a real anomaly | 91% |
| Anomalies found, of those that affect 10 or more records | 76% |
| Anomalies found, of all | 69% |

- **Found reliably:** slowdowns, degradations, reagent shifts, and most drifts and outages.
- **Often missed:** workload spikes (27 of 61), error bursts (24 of 36) and rejection surges (31
  of 46). Most misses are in the departments with few samples. Two failures in ten tests are not
  enough to be sure.
- **Most false alarms:** queues. 16 of 40 queue alerts had no simulated cause. Long queues also
  form by chance.

The target is an F1 score of 0.90. These numbers give 0.83, so it may well not be reached.

## Rules for the evaluation

Session 8 compares these detectors with alternatives, including Isolation Forest. The rules were
written down before any of it was run:

- **Reserved data.** The final scores come from seeds 101 to 110, with default settings. Nobody
  has generated or looked at them. The default dataset and seeds 1 to 4 are for development.
- **Split by time.** Days 1 to 60 are for fitting, days 61 to 120 for choosing thresholds, and days
  121 to 180 for scoring.
- **A correct alert** names the right department, and the right instrument if both name one. It is
  raised between the start of the anomaly and 6 hours after its end, or 72 hours for the lasting
  kinds. The anomaly must be able to cause it:

| Alert | Accepted causes |
|---|---|
| `workload` | `workload_spike` |
| `queue_length` | `workload_spike`, `processing_slowdown`, `instrument_outage`, `performance_degradation` |
| `turnaround_time` | `processing_slowdown` |
| `performance_degradation` | `performance_degradation` |
| `failure_rate` | `error_burst`, `performance_degradation` |
| `rejection_rate` | `rejection_surge` |
| `measurement_shift` | `measurement_drift`, `reagent_shift` |
| `instrument_outage` | `instrument_outage` |

- **Any other alert is false,** also if it describes something real, such as a queue by chance.
- **A repeated alert** for the same anomaly and category is counted separately, not as correct.
- **Smallest size.** An anomaly counts from 10 affected records. Scores are reported with and
  without this limit.
- **The warm-up is left out,** with anomalies that start in it and their alerts.

Added in Session 8, after trying the scoring on seeds 1 to 4 and before generating the reserved data:

- **The main result** is LabFlow's detection as it is shipped, with the thresholds from Session 7,
  for anomalies of 10 or more records.
- **Every method gets the same treatment:** the same evidence, the same condition on the size of the
  effect, and the same rules for opening and closing an alert. Only the score differs.
- **Thresholds** of the other methods are chosen per category from one list, for the best F1 on days
  61 to 120 of all ten datasets together. LabFlow's scores are also tested this way.
- **One alert is credited to one anomaly.** A repeated alert counts neither for nor against
  precision. Precision with repeats counted as false is reported as well.
- **An alert for an anomaly that does not count,** because it is too small or began before day 121,
  is left out.
- **Uncertainty** comes from drawing the ten datasets again 2,000 times.
- **Nothing is changed after seeing the results.** If an error in the scoring is found later, it is
  corrected and reported.
