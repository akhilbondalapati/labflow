# Database

The schema is defined in [backend/app/models](../backend/app/models) and created by the
migrations in [backend/migrations](../backend/migrations/versions). A test compares the two
in PostgreSQL's own catalog, including check constraints, which Alembic's comparison ignores.

## Tables

```mermaid
erDiagram
    laboratories ||--o{ instruments : has
    departments ||--o{ instruments : has
    departments ||--o{ test_definitions : offers
    test_definitions ||--o{ unit_conversions : "can be reported in"
    laboratories ||--o{ samples : receives
    laboratories ||--o{ reagent_batches : uses
    samples ||--|{ test_results : "is tested by"
    test_definitions ||--o{ test_results : defines
    instruments |o--o{ test_results : runs
    reagent_batches |o--o{ test_results : "is used in"
    ingestion_runs ||--o{ test_results : loaded
    ingestion_runs ||--o{ rejected_records : refused
    model_versions ||--o{ detected_anomalies : raised
    model_versions ||--o{ forecast_runs : "is used by"
    forecast_runs ||--o{ forecast_series : covers
    forecast_series ||--o{ workload_forecasts : "day by day"
    instruments |o--o{ forecast_series : concerns
    instruments |o--o{ detected_anomalies : concerns
```

| Group | Tables | Purpose |
|---|---|---|
| Reference | `laboratories`, `departments`, `instruments`, `reagent_batches`, `test_definitions`, `unit_conversions` | What exists |
| Results | `samples`, `test_results` | What happened. These are the large tables |
| Ingestion | `ingestion_runs`, `rejected_records` | Where data came from, and what was refused |
| Analysis | `model_versions`, `detected_anomalies`, `forecast_runs`, `forecast_series`, `workload_forecasts` | What the models concluded |

The specification suggests three more tables, which were left out on purpose:

- **Processing events.** A test has exactly three times: arrival, start and completion. They
  are columns of `test_results`. A row per event would triple the row count, and measuring a
  duration would need a self-join.
- **Data quality alerts.** Refused rows are in `rejected_records`. An unusual *rate* of them
  is an anomaly, stored in `detected_anomalies` with the category `rejection_rate`.
- **Operational metrics.** These are precomputed totals. Session 10 will add them where
  measurements show a need. The yearly query below is the first candidate.

## Rules the database enforces

Ingestion validates data first and explains each rejection. The constraints are the last line
of defence: a bug in the pipeline causes an error instead of storing bad data. Each one has a
test, and a further test fails if a constraint is added without one.

- **Repeated ingestion is harmless.** `source_record_id` is unique.
- **No row disappears.** A run's `received` must equal accepted + rejected + duplicates.
- **A status and its fields agree.** A completed result needs a value, and a queued one
  cannot have a start time.
- **Times make sense.** Tests start after arrival, end after they start and last at most a
  day.
- **Related rows belong together.** A result cannot use an instrument from another
  laboratory or department ([ADR 0005](adr/0005-guarded-duplicate-columns.md)). Checking this
  takes about 40% of loading time ([measurements](INGESTION.md#speed)).
- **Unusual results are allowed.** Nothing compares a value with its reference range.

## Indexes

Unique constraints bring their own indexes. Only three others exist. Each serves a query in
[named_queries.py](../benchmarks/named_queries.py), and a test fails if one does not.

| Query | No index | Chosen index | Best B-tree tried |
|---|---|---|---|
| `daily_workload` | 29.1 ms | 6.8 ms, times | 1.8 ms, 40 MB |
| `department_throughput` | 26.8 ms | 5.9 ms, times | 0.8 ms, 31 MB |
| `turnaround_distribution` | 29.2 ms | 9.0 ms, times | 4.2 ms, 49 MB |
| `instrument_run_times` | 29.4 ms | 6.3 ms, times | 1.5 ms, 31 MB |
| `open_work` | 28.1 ms | 0.02 ms, open | same index |
| `sample_detail` | 21.3 ms | 0.02 ms, sample (16 MB) | same index |
| `rejections_by_day` | 2.9 ms | none | 0.6 ms, 0.5 MB |
| `yearly_workload` | 274 ms | none | not used by PostgreSQL |

Medians of nine runs over 1,031,367 results (a 132 MB table), using one laboratory and 30
days where the query has filters. Measured on 2026-12-27 on an Apple M3 Pro, with PostgreSQL
18.7 in Docker, default settings, a warm cache and one query at a time. Run
`make benchmark-indexes` to repeat it. All alternatives are in
[index_benchmark.json](../benchmarks/results/index_benchmark.json), dated in UTC.

- **`ix_test_results_times`** is a BRIN index that covers four queries in about 40 kB.
  [ADR 0006](adr/0006-brin-for-time-ranges.md) explains the choice.
- **`ix_test_results_open`** contains only queued and running tests, so it stays tiny however
  much history there is.
- **`ix_test_results_sample`** finds the tests of a sample. PostgreSQL also needs it when a
  sample changes, to check the foreign key.
- **`yearly_workload`** reads every row, so no index helps. It misses the 200 ms target and
  needs precomputed totals.

These are database times for single queries, not API latency. Session 10 will measure that
under concurrent load, which may justify a larger index.

## Partitioning

`test_results` is not partitioned. A million rows take 132 MB and fit in memory. Partitioning
by time would also weaken idempotency, because PostgreSQL requires every unique key to
include the partition column, so `source_record_id` alone could no longer be unique. It would
be worth another look at tens of millions of rows, or if old data had to be removed regularly.

## Migrations and roles

`make up` runs `python -m app.migrate` before the API starts. In one transaction it applies
missing migrations and sets up the API's role.

| Role | Can | Used by |
|---|---|---|
| `labflow` | Everything | Migrations only |
| `labflow_api` | Read, insert and update rows | The API |

The API cannot delete rows or change tables, so a flaw in it cannot erase the audit trail.

To change the schema, edit the models and then run this from `backend/`:

```bash
uv run --env-file ../.env alembic revision --autogenerate --rev-id 0006 -m "short description"
```

Always read the generated file. Alembic misses changed check constraints and leaves enum
types behind on downgrade. The migration tests catch both.
