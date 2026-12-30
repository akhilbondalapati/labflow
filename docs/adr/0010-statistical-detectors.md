# ADR 0010: One statistical test for each kind of anomaly

Status: accepted, 2026-12-28. [ADR 0011](0011-no-isolation-forest.md) has the comparison
with Isolation Forest.

## Context

The specification asks for z-scores, median absolute deviation, interquartile range, rolling
statistics and moving averages, and for more complex models only where they are better. Each alert
must explain itself.

## Decision

Each kind of anomaly has its own small detector, with the statistic that fits its data:

- **Counts and rates** use exact tail probabilities. Three failures in nine tests are far from a
  bell curve, so an ordinary z-score would be wrong.
- **Run times** use medians, because a few extreme values must not move the baseline.
- **Queues** use quartiles, because they are zero most of the time.

All probabilities are converted to standard deviations, so that one threshold means the same
everywhere. Alerts are calculated from all stored data each time and matched with the stored ones.

## Why

- **It explains itself.** "6 of 29 tests failed, and the usual rate is 0.8%" can be checked by hand.
- **It needs no training** and no labels, and it adapts to each instrument.
- **Starting over each time is simple and fast enough.** An incremental version would have to
  remember its state and repair it whenever a late file arrives.

## Consequences

- NumPy and SciPy are now dependencies of the backend.
- `instrument_outage` was added to the categories of the specification. An outage shows as a
  missing signal, which none of the others describes well.
- An alert is only as good as its window. In a department with 20 samples a day, a short problem
  leaves too few tests to be sure, whatever the method.
- A moving average is not used. The evaluation includes one, and it is worse.
- If a level changes for good, the alert stays open until the baseline has followed, which takes
  about two weeks.
