# ADR 0001: One service and one database

Status: accepted, 2026-12-27

## Decision

Build one FastAPI application with internal modules (ingestion, analytics, anomaly
detection, forecasting) and one PostgreSQL database. Add no message broker, cache or
separate service until a measurement shows the need.

## Why

- The target load is about a million records and 1,000 records per second, which one
  PostgreSQL server can plausibly handle. Session 5 benchmarks will test that.
- Loading results and updating the audit trail in one transaction is simple in one
  database. Across services it needs distributed coordination.
- One deployable unit is easier to run, test and explain.

## Consequences

- Long ingestion jobs must not run inside API request threads. The plan is a worker process
  from the same codebase that claims jobs from a PostgreSQL table with
  `FOR UPDATE SKIP LOCKED`, so no queue service is needed.
- All modules share one database's capacity. If that becomes the limit, the options are a
  read replica for analytics or partitioned tables.
