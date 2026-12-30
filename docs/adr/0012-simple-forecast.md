# ADR 0012: One simple forecast for every place, with intervals from its own errors

Status: accepted, 2026-12-29

## Context

The specification asks for seven-day forecasts, a comparison of methods from naive to gradient boosting,
and the simpler model where it performs as well. It also asks for a defensible prediction interval.

## Decision

- LabFlow forecasts with a smoothed level times a weekday pattern. All places use the same settings.
- Intervals come from the method's errors on past days (split conformal prediction).
- Holt-Winters, SARIMA and gradient boosting stay in `benchmarks/`. statsmodels and scikit-learn are
  development dependencies and not part of the application image.
- Each run is stored with its training period, its accuracy and what it would have said for the last four
  weeks. This replaces the first version of the forecast table, which nothing had written to.

## Why

- **Complexity gains nothing on this data.** On ten reserved datasets, the four best families of methods
  are within 1% of each other.
- **Simple averages fail when demand changes.** They are as good or 2% better on ordinary data. After a
  drop of 30%, the average of all weeks is twice as wrong as repeating last week.
- **Holt-Winters is the honest runner-up.** It is equally good on ordinary data and 4% better after a
  change. Against it: four parameters per place that have to be estimated by an optimizer, which can fail
  to converge, and statsmodels with pandas in the image. The gain does not pay for that yet.
- **Past errors need no assumption about the noise.** Poisson intervals contained only 54% of the actual
  numbers of tests, instead of 90%.

## Consequences

- A forecast can be recalculated by hand, and 108 series with their backtests take under a second.
- The settings are global. A place with unusual habits does not get its own.
- A sudden change is taken in by half after one week, and three quarters after two. The intervals stay
  wide for eight weeks.
- The migration refuses to run if the old forecast table contains rows, instead of deleting them.
