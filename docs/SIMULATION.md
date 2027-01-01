# Synthetic data

LabFlow has no real laboratory data. This page explains how the data is generated, which
parts are invented, and what that means for results measured on it.

## Use it

```bash
make data
```

For anything else, run the generator directly from `simulation/`:

```bash
uv run python -m labsim --out ../data/small --days 30 --laboratories 1 --seed 7
```

| Option | Effect |
|---|---|
| `--config FILE` | Read parameters from a TOML file, such as those in `simulation/configs` |
| `--seed`, `--days`, `--laboratories` | Override the main parameters |
| `--format csv` or `jsonl` | Output format |
| `--first-id` | First number of records and samples. Data that is added to another run needs its own numbers |
| `--partition day` | One file per delivery day, to imitate incremental feeds |
| `--force` | Replace an earlier output. Folders it did not create are never touched |

Every parameter and its default is in [config.py](../simulation/labsim/config.py). To scale
up, add laboratories or days, because raising the samples per day also makes queues longer.

## Output

```
data/default/
├── source/records.csv          what LabFlow ingests
└── ground_truth/               for evaluation only
    ├── record_labels.csv       damaged or anomalous rows, by file and line
    ├── episodes.csv            each operational anomaly
    └── manifest.json           parameters, checksums, expected row counts
```

Each row is one test run. A row's `processing_status` decides which fields may be empty:

| Status | Legitimately empty |
|---|---|
| `completed` | Reference range, for tests that have none |
| `failed` | Also the result and quality control status |
| `in_progress` | Also the completion time |
| `queued` | Also the start time, instrument, instrument status and reagent batch |

## How it works

1. **Plan.** Anomalies and reagent batches are placed on the timeline first.
2. **Demand.** Samples arrive at random (Poisson) at a rate that depends on hour, weekday,
   growth and daily noise. Each sample needs one or more tests.
3. **Queues.** Each department serves tests in arrival order. A test takes the channel that
   has been free the longest, and waits if none is free.
4. **Measurement.** A result is a random true value plus imprecision, reagent batch bias and
   any drift. The same error drives quality control: beyond 2 SD is a warning and beyond
   3 SD is a failure.
5. **Damage.** Some finished records are corrupted, duplicated or delayed.

Each part has its own random stream. Turning anomalies off therefore leaves the ordinary
workload exactly the same, so the effect of an anomaly can be measured directly.

## Operational anomalies

| Kind | Scope | Duration | Strength |
|---|---|---|---|
| `workload_spike` | Department | 4 to 10 h | Demand × 1.6 to 3.0 |
| `processing_slowdown` | Instrument | 4 to 12 h | Run time × 1.4 to 3.0 |
| `instrument_outage` | Instrument | 2 to 8 h | No runs start |
| `error_burst` | Instrument | 4 to 12 h | 8 to 35 points more failures |
| `rejection_surge` | Department | 4 to 24 h | 8 to 35% of records corrupted |
| `performance_degradation` | Instrument | 5 to 12 days | Run time rises to × 1.3 to 2.0, with more failures |
| `measurement_drift` | Instrument | 5 to 12 days | Results drift by up to 3 to 15% |
| `reagent_shift` | Department | One batch | Results shift by 2 to 10% |

Anomalies in one department are at least a day apart, so each effect has one known cause.
Each kind is spread across the timeline so that a chronological split has examples in every
part. Weekly maintenance, daily noise, small differences between instruments and ordinary
batch changes are normal behaviour, and a detector should not flag them.

## Damaged records

| Fault | A correct pipeline should |
|---|---|
| `missing_field`, `invalid_timestamp`, `non_numeric_result`, `unknown_unit`, `truncated_row` | Reject |
| `event_order` (arrived before collection) | Reject |
| `impossible_duration` (negative, or 30 days or more) | Reject |
| `duplicate_conflicting` (same ID, different result) | Keep the first and reject the second |
| `duplicate_exact` | Skip as a duplicate |
| `alternative_unit`, `offset_timestamp` | Convert, then accept |
| `late_delivery` (1 to 36 hours late) | Accept |

A record has at most one fault. Results outside the reference range are **not** faults.
About one in eight results falls outside it, and those records must be accepted.

## Default dataset

Measured with seed 42, three laboratories and 180 days. Waiting and turnaround times are in
minutes and leave out records affected by anomalies.

| Department | Records | Wait P50 / P95 | Turnaround P50 / P95 | Busy, weekdays 08:00 to 11:00 |
|---|---|---|---|---|
| Hematology | 69,872 | 3 / 14 | 7 / 18 | 61% |
| Clinical chemistry | 77,906 | 0 / 14 | 8 / 22 | 62% |
| Immunology | 19,088 | 0 / 25 | 30 / 57 | 60% |
| Molecular diagnostics | 10,792 | 0 / 45 | 87 / 145 | 70% |

The file has 189,202 rows. A correct pipeline accepts 183,381, rejects 4,256 and skips
1,565 duplicates. There are 98 anomalies, which affect 5% of records.

## What is invented

- **Units and reference ranges** are simplified textbook values for adults.
- **Everything else is a judgement**, not a fit to real data: volumes, run times, capacity,
  failure rates, fault rates and anomaly strengths.
- **Results are independent.** There are no patients, no links between a sample's tests, and
  no difference in results by laboratory or time of day.
- **Simplified operations:** no urgent samples, no staff shifts, no repeat runs after a
  failure, one shared time zone (UTC), and no yearly seasonality or public holidays.

## What this means for evaluation

- **Some anomalies cannot be detected.** 23 of the 98 affect fewer than 10 records, mostly
  in the two low-volume departments, and a few affect only one or two. `episodes.csv` lists
  `records_affected`. Any minimum size for scoring must be chosen before results are seen,
  and scores must be reported with and without it.
- **Some kinds are rare.** The default dataset has only 4 reagent shifts, 6 measurement drifts
  and 6 performance degradations. Scores for them need several seeds or a larger dataset.
- **Forecasting is easier than in reality.** Predicting each day from the same weekday a week
  earlier already gives a mean error of about 8% for total volume and 12 to 14% for one
  laboratory. The 15% target alone proves little, so a model must beat that baseline.
  [FORECASTING.md](FORECASTING.md#results) compares nine methods with it.
- **Good scores show that the methods work on this simulator**, not that they would work in
  a real laboratory.
