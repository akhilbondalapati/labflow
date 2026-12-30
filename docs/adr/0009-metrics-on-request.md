# ADR 0009: Calculate metrics on request from stored results

Status: accepted, 2026-12-27. Counts per day and time in use now come from stored totals, see
[ADR 0013](0013-daily-totals.md).

## Context

The dashboard needs throughput, turnaround, backlog, utilization and data quality for any period
and any combination of filters. They could be calculated for each request, or stored in advance as
totals per hour or day.

## Decision

Every metric is calculated on request from `test_results` and `rejected_records`. Nothing derived is
stored. Each request reads one snapshot.

## Why

- **One definition.** A stored total can differ from the rows it came from, for example after a
  queued test is updated to completed or a file is ingested again.
- **Exact percentiles.** The P95 of a month cannot be calculated from 30 daily P95 values.
- **Past backlogs come for free.** A test was open at a moment if it had arrived and not ended, and
  both times are stored.
- **It is fast enough for the usual question.** While designing, single requests were timed on
  about a million results. All endpoints answered a 30-day question for eight laboratories in 13 to
  140 ms. This is a first look, not the benchmark that Session 10 will make.

## Consequences

- A full year is slow: about 1.1 s for the overview and 1.8 s for turnaround times, on the same
  data. Both miss the target of 200 ms. Session 10 decides, after measuring under load, whether
  counts per day should be precomputed. Percentiles would still need the rows or an approximation.
- Rejected rows now store their instrument, so that data quality can be filtered by it (migration
  0004). Rows rejected before that keep it empty and are reported as `unattributed`.
