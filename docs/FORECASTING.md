# Workload forecasting

LabFlow predicts how many tests and samples arrive on each of the next seven days, with an interval
that should contain the actual number nine times out of ten.

## Use it

```bash
make ingest
make forecast
```

The command prints how accurate the method was on past days. The forecasts are at
`/api/v1/forecasts` ([API.md](API.md#forecasts)). Run it again after new data has been ingested.
Without new data, nothing is stored.

| Forecast of | Tests | Samples |
|---|---|---|
| Everything, each laboratory, each department, each department of a laboratory | Yes | Yes |
| Each test category, overall and per laboratory | Yes | |
| Each instrument | Yes | |

A place needs 56 days of history. One with less is stored without a forecast, and the API says
`insufficient_history`.

## The method

**forecast = current level × usual pattern of a week**

1. **Pattern.** The average Monday, Tuesday and so on of the last 26 weeks. It changes slowly, so
   many weeks count equally.
2. **Level.** How busy recent days were compared with that pattern. Recent days count more: after 7
   days, a day has lost half its weight. Comparing with the pattern keeps a quiet Sunday from looking
   like falling demand.

This is exponential smoothing with a fixed weekday pattern. It has no parameters that are fitted, and
takes 25 lines ([model.py](../backend/app/forecasting/model.py)).

| Setting | Default | How it was chosen |
|---|---|---|
| `half_life_days` | 7 | The fastest one whose error was within 2% of the best, on seeds 1 to 4 |
| `pattern_weeks` | 26 | All of the default dataset |
| `coverage` | 0.9 | Convention |
| `calibration_days` | 56 | Eight weeks. 28 and 200 days gave nearly the same intervals |
| `min_history_days` | 56 | 28 days for the first forecast, and 28 days of errors for the interval |

Any of them can be changed in a TOML file: `python -m app.forecasting --config FILE`. Other settings
count as another version of the model.

## Prediction intervals

The width comes from the method's own past errors. No distribution is assumed (split conformal
prediction):

1. Make the forecast that would have been made on each past day, using only earlier data.
2. Divide each error by the square root of the forecast. The noise of a count grows that way, so quiet
   and busy days can be compared.
3. Take the size that 90% of the errors of the last 56 days stayed below. That times the square root of
   the new forecast is the margin on both sides.

Limits are rounded away from the forecast, because counts are whole numbers, and are never negative.

**The assumption** is that errors keep their usual size. The mathematical guarantee needs errors that
are independent of their order. Daily errors overlap and are not quite like that, so the coverage is
measured below instead of taken for granted.

## What counts as a day

- A test or sample belongs to the **UTC day it arrived**, as in the analytics. Rejected rows do not
  count.
- The last day is used once something happened in its last hour (after 23:00 UTC). An incomplete
  day would look like falling demand.
- **A day without any records is zero**, not missing. If nothing arrived anywhere, `make forecast`
  prints a warning, because a file may be missing.
- Days before the first test of a place do not count as zero.

## What is stored

| Table | Content |
|---|---|
| `model_versions` | Method and settings |
| `forecast_runs` | When it ran, first and last day of data, accuracy per level |
| `forecast_series` | Each place, its days of history and its accuracy |
| `workload_forecasts` | One row per day: forecast and interval |

Besides the next seven days, a run stores what the method would have said for the last four weeks,
each week from the data before it. The interface can therefore show forecasts next to what happened. A
test checks that these rows equal the forecasts that an earlier run had really made.

## Evaluation rules

Fixed before the reserved datasets were generated.

- **Data.** Ten datasets of 180 days and three laboratories (seeds 201 to 210), with all anomalies and
  damaged records, read through the real ingestion. The method and its settings were chosen on seeds 1
  to 4 only.
- **Backtest.** Forecasts start on day 60 and then every eighth day. Each uses only earlier days. Every
  eighth, because the forecasts then never overlap, and each weekday occurs at each distance.
- **All 108 series** of every dataset count.
- **Main measure.** Mean absolute error divided by that of the seasonal naive forecast, which repeats
  the same weekday of the week before. It is calculated for each of the 11 levels, and the levels are
  combined by their geometric mean. Below 1 is better than the baseline.
- **The 15% target** is the MAPE of the total daily number of samples. MAPE leaves out days with zero,
  where it is undefined, and says how many. WAPE includes them.
- **Uncertainty.** Datasets are drawn again 2,000 times, with the same draws for every method.
- **When demand changes.** The same data with 30% fewer tests from day 100 on, for forecasts that start
  at least a week later. The simulator has no such changes, and a method that only works without them
  would be a poor choice.
- **The limit.** The forecast of someone who knows the simulator's planned demand. What remains is
  chance.
- **Choice.** The simplest method within 2% of the best error on ordinary data, unless it fails when
  demand changes. Nothing is changed after seeing these datasets.

| Method | Idea |
|---|---|
| Historical mean | The average of all days |
| Naive | The last day |
| Seasonal naive | The same weekday one week earlier |
| Weekday mean | The average of the same weekday, over 4, 8 or all weeks |
| **Weekday smoothing** | LabFlow |
| Holt-Winters | Smoothing of level, damped trend and weekday factors, fitted for each series |
| SARIMA | (1,0,1)(0,1,1) with a weekly period on logarithms, fitted for each series |
| Gradient boosting | One model for all series, with lags, rolling means and the weekday |

Holt-Winters and SARIMA estimate their parameters at every fourth start and apply them to all data
since. Gradient boosting is trained at every start.
