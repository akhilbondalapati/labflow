# ADR 0013: Keep totals per day with triggers, and percentiles exact

Status: accepted, 2026-12-30. Replaces a part of [ADR 0009](0009-metrics-on-request.md).

## Context

ADR 0009 calculates every metric from the stored results, and left the question of totals to a
measurement under load. That measurement shows five of twelve endpoints above 200 ms with ten clients,
although a question about a month finds its rows quickly. The time goes into calculating.

## Decision

- Two tables hold totals: `daily_tests` and `instrument_days`.
- Triggers on `test_results` update them in the same transaction. The API's role may read them but not
  write to them.
- Everything that cannot be added up from days still comes from the results: percentiles, numbers of
  samples, backlogs, and hours.

## Why

**Triggers, instead of code in the pipeline.** ADR 0009 worried that totals could differ from their
rows. With triggers, no way of changing a result can forget them, including corrections by hand. This is
the same idea as in [ADR 0005](0005-guarded-duplicate-columns.md): a copy is fine if the database
guarantees it.

**Triggers, instead of a materialized view.** A view is only correct after a refresh, and a refresh
calculates the whole year again. Answers during an ingestion would mix old totals with new rows.

**Time in use is calculated again, not added.** Runs of an instrument overlap, so a new run does not
simply add its length. The trigger calculates the affected days from all their runs.

**No approximate percentiles.** Histograms per day would make a year fast as well, but every P95 would
be slightly wrong. Packing the durations was enough for a month.

**No larger index.** ADR 0006 named a B-tree as the first alternative. Reading is not what takes the
time, so it would not help.

## Consequences

- Questions about a month are about 3 to 7 times as fast under load.
  [PERFORMANCE.md](../PERFORMANCE.md) has the numbers.
- Loading a million records takes about 22% longer. At 13,857 records per second, it is still far above
  its target of 1,000.
- Single inserts suffer most, because the triggers run once per statement. Whoever writes results should
  write many at once, as the pipeline does.
- The totals are correct only if one process at a time writes results, because two could calculate the
  same instrument's day without seeing each other's runs. The ingestion lock ensures that.
- Some logic lives in the database, where it is easier to overlook. It is in one migration, and a test
  changes results at random and compares the totals with plain Python.
