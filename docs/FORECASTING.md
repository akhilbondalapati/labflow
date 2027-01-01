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

**In short:** on ten datasets that were kept aside, the forecast of all samples per day is off by 5.4%
on average (MAPE, target below 15%). Its error is 24% smaller than that of repeating last week. The
best possible is about 5.0%, because daily demand is partly chance. The intervals contain 90 to 94% of
the actual numbers. All of this is simulated data. [Results](#results)

## The method

**forecast = current level × usual pattern of a week**

```mermaid
flowchart LR
    stored[("Results")] --> count["Count per day<br/>for 108 series"]
    count --> pattern["Pattern<br/>26 weeks"]
    count --> level["Level<br/>recent days count more"]
    pattern & level --> forecast["Next 7 days"]
    count --> backtest["Repeat for every past day,<br/>with earlier days only"]
    backtest --> errors["Errors of<br/>the last 56 days"]
    errors --> interval["90% interval"]
    forecast & interval --> run[("forecast_runs,<br/>workload_forecasts")]
```

1. **Pattern.** The average Monday, Tuesday and so on of the last 26 weeks. It changes slowly, so
   many weeks count equally.
2. **Level.** How busy recent days were compared with that pattern. Recent days count more: after 7
   days, a day has lost half its weight. Comparing with the pattern keeps a quiet Sunday from looking
   like falling demand.

This is exponential smoothing with a fixed weekday pattern. It has no parameters that are fitted, and
[the code](../backend/app/forecasting/model.py) fits on one screen.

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
[measured](#are-the-intervals-right) instead of taken for granted.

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

## Results

Measured on 2026-12-30 (UTC) and stored in
[forecast_evaluation.json](../benchmarks/results/forecast_evaluation.json). `make
benchmark-forecasts` repeats it in about three minutes, with identical numbers.

Error compared with repeating last week (1.00), with 95% intervals:

| Method | Ordinary data | After demand drops by 30% | MAPE of all samples, ordinary |
|---|---|---|---|
| Naive | 2.86 | 2.60 | 45.8% |
| Historical mean | 2.20 | 2.25 | 41.4% |
| Seasonal naive | 1.00 | 1.00 | 7.2% |
| Weekday mean, 4 weeks | 0.80 (0.78 to 0.81) | 1.06 (1.04 to 1.09) | 5.7% |
| Weekday mean, 8 weeks | 0.75 (0.74 to 0.77) | 1.35 (1.32 to 1.39) | 5.3% |
| Weekday mean, all weeks | **0.74** (0.73 to 0.75) | 2.03 (1.99 to 2.08) | 5.3% |
| **Weekday smoothing (LabFlow)** | 0.76 (0.74 to 0.77) | 0.87 (0.86 to 0.88) | 5.4% (5.2 to 5.7) |
| Holt-Winters | 0.76 (0.75 to 0.77) | **0.83** (0.82 to 0.84) | 5.4% |
| SARIMA | 0.75 (0.74 to 0.77) | 0.89 (0.86 to 0.91) | 5.4% |
| Gradient boosting | 0.76 (0.74 to 0.77) | 0.97 (0.95 to 0.99) | 5.8% |
| Limit | 0.70 (0.69 to 0.72) | 0.70 (0.69 to 0.71) | 5.0% |

What this shows:

- **More complex methods gain nothing here.** LabFlow, Holt-Winters, SARIMA and gradient boosting are
  within 1% of each other on ordinary data. The simulator's demand is a weekday pattern with slow growth
  and noise, and there is nothing else to learn.
- **Averaging all weeks is 2% better on ordinary data, and useless after a change.** That is why the
  choice does not depend on ordinary data alone.
- **Holt-Winters adapts better.** After the drop, its error is 4% lower than LabFlow's (2 to 6%). It is
  the first candidate if demand turns out to change often.
  [ADR 0012](adr/0012-simple-forecast.md) explains why it is not used now.

### By level

| Forecast of | MAPE | WAPE | RMSE per day | Better than last week by | Days with zero |
|---|---|---|---|---|---|
| All samples | 5.4% | 5.1% | 25.6 | 24% | 0 |
| All tests | 5.8% | 5.5% | 72.2 | 22% | 0 |
| Laboratory, samples | 9.6% | 9.0% | 15.1 | 25% | 0 |
| Laboratory, tests | 10.4% | 9.7% | 43.0 | 24% | 0 |
| Department, tests | 11.3% | 8.8% | 33.3 | 25% | 0 |
| Test category | 16.9% | 9.9% | 15.6 | 25% | 3 of 11,550 |
| Department of a laboratory, tests | 21.4% | 15.4% | 19.5 | 25% | 0 |
| Instrument | 22.3% | 15.9% | 10.1 | 25% | 10 of 25,200 |
| Category in a laboratory | 32.0% | 17.3% | 9.1 | 25% | 328 of 34,650 |

**Small places miss 15%, and no method could reach it.** Even the limit, which knows the planned demand,
has a MAPE of 21% for instruments and 31% for a category in a laboratory. With ten tests a day, chance
alone moves the number by about a third. MAPE also punishes small counts most: predicting 3 when 1 arrives is an error
of 200%. WAPE is the fairer number there.

A forecast for the seventh day is about as good as one for the first (4.7 to 6.2%, in no order),
because nothing in the data moves gradually away from its level.

### Are the intervals right?

| | LabFlow, ordinary | Width / volume | Poisson, ordinary | LabFlow, after the drop |
|---|---|---|---|---|
| All samples | 92% | 0.22 | 80% | 97% |
| All tests | 91% | 0.23 | 54% | 98% |
| Laboratory, tests | 90% | 0.40 | 54% | 96% |
| Department of a laboratory, tests | 92% | 0.65 | 67% | 94% |
| Instrument | 93% | 0.68 | 82% | 95% |

The intention is 90%, and every level is between 90 and 94%. Small counts are a little above, because
limits are rounded away from the forecast. Weekdays and weekends are both covered.

The simplest alternative, a Poisson interval around the forecast, is right far too rarely. Tests come
in groups, because one sample needs several, and whole days are busier than others. Past errors
contain both effects without anyone having to model them.

## Known weaknesses

- **A sudden change is taken in gradually:** half of it after one week, three quarters after two. For the
  total of all places, the forecast is then even worse than repeating last week (by 4% for samples and 8%
  for tests), because the total has so little noise that last week is a good guide. For the other levels
  it stays 11 to 22% better.
- **After a change, intervals are too wide.** The large errors count for eight weeks. Coverage rises to 94
  to 98%, and the width for all samples more than doubles. In the first days after a change, which are not
  scored here, forecasts are simply wrong.
- **No holidays and no yearly seasons.** The simulator has none. Real laboratories do.
- **Late files.** A day whose records arrive days later looks quiet until they do.
- **Unusual days are not removed.** A spike or an outage found by the anomaly detection still counts as
  ordinary demand.
- **Levels are forecast separately**, so the laboratories need not add up exactly to the total.
- **Seeds 201 to 210 have been seen.** Judging another version of the method needs new ones.

## How it was checked

- **Nothing looks ahead.** Changing later days changes no earlier forecast or interval. An
  integration test forecasts, ingests another week, forecasts again, and finds the first forecast
  unchanged among the past weeks of the second run.
- **Counts** of every place and day are compared with a second count of the source files in plain Python.
- **Planted bugs.** 51 bugs were planted one at a time. The tests caught 44, and 50 after more tests
  were added. The last one trains gradient boosting on one start day fewer, which is harmless.
