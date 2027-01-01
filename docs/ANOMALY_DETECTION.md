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

## Steps

```mermaid
flowchart LR
    stored[("Results and<br/>rejected rows")] --> read["Read<br/>one snapshot, as arrays"]
    read --> score["Score<br/>8 detectors, every place and hour,<br/>against its own past"]
    score --> chance{"Not chance?<br/>score ≥ threshold"}
    chance -->|yes| matters{"Does it matter?<br/>effect ≥ smallest"}
    matters -->|yes| join["Join hours<br/>to one alert"]
    join --> explain["Explain<br/>in a sentence"]
    explain --> alerts[("detected_anomalies")]
    key[("Answer key of<br/>the simulator")] -.->|"evaluation only"| evaluate["Precision, recall, F1"]
    alerts -.-> evaluate
```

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

**Rejected rows count once**, in the first file that had them. Whoever corrects a few rows usually sends the
whole file again. Before this rule, a file with the default dataset twice in it, sent
after the original, raised 116 false alerts.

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

Each alert also keeps its `series`: observed, expected and score for every hour from a week before it to a day
after it. The interface draws it. It is stored rather than calculated when asked for, because it then shows
what the detector saw, and because detection has to read everything. All its values are for windows of the same
length as the alert's, since the samples of three hours cannot be compared with those of ten. An alert from before
migration 0008 gets its series from the next `make detect`.

Detection reads everything each time. That takes 1.2 seconds for 183,000 tests. A million tests
take 7.5 seconds and 0.9 GB of memory.

## How good it is

**The F1 score is 0.79, with a 95% interval of 0.74 to 0.82. The target of 0.90 is not reached.** 87%
of the scored alerts are correct, and 71% of the anomalies are found (175 of 245).

This was measured once, on ten synthetic datasets that nobody had looked at before, by rules that
were [written down first](#rules-for-the-evaluation). `make benchmark-anomalies` repeats it in
about 75 seconds, and
[anomaly_evaluation.json](../benchmarks/results/anomaly_evaluation.json) has every number.

### Compared with other methods

| Method | Precision | Recall | F1 (95% interval) | PR-AUC | False-positive rate | Median delay |
|---|---|---|---|---|---|---|
| **LabFlow, as shipped** | 0.87 | 0.71 | 0.79 (0.74 to 0.82) | 0.37 | 0.051% | 5 h |
| LabFlow, thresholds chosen like the others | 0.93 | 0.71 | 0.80 (0.77 to 0.84) | 0.37 | 0.019% | 5 h |
| Isolation Forest on LabFlow's scores | 0.77 | 0.51 | 0.61 (0.59 to 0.64) | 0.33 | 0.026% | 4 h |
| Isolation Forest per category | 0.85 | 0.41 | 0.56 (0.52 to 0.58) | 0.26 | 0.044% | 7 h |
| One Isolation Forest | 0.37 | 0.40 | 0.39 (0.35 to 0.42) | 0.18 | 0.058% | 7 h |
| Z-score (rolling mean and deviation) | 0.88 | 0.37 | 0.52 (0.47 to 0.56) | 0.23 | 0.005% | 8 h |
| Interquartile range | 0.73 | 0.40 | 0.52 (0.47 to 0.56) | 0.22 | 0.017% | 7 h |
| Moving average (EWMA) | 0.78 | 0.38 | 0.51 (0.46 to 0.56) | 0.21 | 0.011% | 7 h |
| Median absolute deviation | 0.70 | 0.40 | 0.51 (0.46 to 0.55) | 0.22 | 0.019% | 8 h |

- **PR-AUC** is calculated for every hour, before any threshold, and averaged over the categories.
- **The false-positive rate** is the share of normal hours in which a false alert was open.
- **Scores by dataset** range from 0.65 to 0.88 for LabFlow, so one dataset alone says little.

**Isolation Forest is worse,** so LabFlow does not use it. It learns which hours are rare, which is not
the same as which hours are bad. The more it relies on LabFlow's own scores, the better it gets, but
it never catches up with them. The version in the third row is the best of about ten that were tried
on development data.

**None of the four classical methods** found an error burst or a rejection surge. Rates based on a few
tests jump around too much for them. The exact binomial test takes into account how many tests there
were. For workload spikes they are as good as LabFlow's detector: the z-score found 21 instead of
22, with 1 false workload alert instead of 8.

### By kind of anomaly

| Anomaly | Found | Findable with hindsight | Best forest | Z-score | Median delay |
|---|---|---|---|---|---|
| Slowdown | 29 of 29 | 29 | 29 | 25 | 2 h |
| Reagent shift | 13 of 13 | 13 | 9 | 10 | 12 h |
| Measurement drift | 19 of 20 | 20 | 15 | 16 | 81 h |
| Degradation | 19 of 20 | 20 | 19 | 16 | 109 h |
| Outage | 32 of 34 | 34 | 33 | 2 | 2 h |
| Error burst | 20 of 29 | 20 | 1 | 0 | 3 h |
| Rejection surge | 21 of 42 | 19 | 14 | 0 | 6 h |
| Workload spike | 22 of 58 | 20 | 5 | 21 | 5 h |

Drifts and degradations take days to find because they start from nothing and grow for 5 to 12 days.

### Why not 0.90

Of the 70 missed anomalies, 66 are workload spikes, rejection surges and error bursts, the kinds
that show only as a higher count. "Findable with hindsight" asks how many of them someone could tell from
chance who knows the exact place, start, end and usual rate. With LabFlow's thresholds, that is 175
of 245, as many as LabFlow finds. Finding exactly those without one false alarm would give an F1 of
0.83.

This is an estimate and not a proven maximum. A detector looks at many windows, so chance sometimes
helps it: LabFlow found 22 spikes, 2 more than hindsight. Lower thresholds find more, at the price
of more false alarms.

Larger simulated anomalies would be easier to find and give a better score. Their sizes were fixed before
any detector existed, and they stay that way.

### By category of alert

| Alert | Correct | False | Repeated | PR-AUC |
|---|---|---|---|---|
| `workload` | 22 | 8 | 0 | 0.21 |
| `queue_length` | 15 | 5 | 1 | 0.05 |
| `turnaround_time` | 29 | 0 | 0 | 0.70 |
| `performance_degradation` | 19 | 0 | 1 | 0.64 |
| `failure_rate` | 24 | 4 | 1 | 0.09 |
| `rejection_rate` | 21 | 1 | 0 | 0.32 |
| `measurement_shift` | 32 | 10 | 13 | 0.33 |
| `instrument_outage` | 32 | 0 | 0 | 0.63 |

- **Without the size limit,** the F1 score is 0.74 (209 of 328 anomalies found).
- **If repeated alerts count as false,** precision is 0.82 instead of 0.87.
- **On the four development datasets,** the same rules and days give 0.81.
- **Possible improvements:** when thresholds were chosen by F1, queue alerts were switched off and
  measurement shifts needed a higher score. That gave 0.80, which is within the uncertainty.
  Nothing was changed after seeing these results. A new version needs new datasets.

## Rules for the evaluation

The first rules were written down in Session 7, before any of the evaluation existed:

- **Reserved data.** The final scores come from seeds 101 to 110, with default settings. Nobody
  had generated or looked at them. The default dataset and seeds 1 to 4 are for development.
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
