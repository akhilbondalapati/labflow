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

`daily_tests` and `instrument_days` are not in the picture. They are calculated from `test_results` and
have no foreign keys of their own.

| Group | Tables | Purpose |
|---|---|---|
| Reference | `laboratories`, `departments`, `instruments`, `reagent_batches`, `test_definitions`, `unit_conversions` | What exists |
| Results | `samples`, `test_results` | What happened. These are the large tables |
| Totals | `daily_tests`, `instrument_days` | Tests per day, and time in use per instrument and day |
| Ingestion | `ingestion_runs`, `rejected_records` | Where data came from, what was refused, and which uploads are waiting |
| Analysis | `model_versions`, `detected_anomalies`, `forecast_runs`, `forecast_series`, `workload_forecasts` | What the models concluded |

The specification suggests two more tables, which were left out on purpose:

- **Processing events.** A test has exactly three times: arrival, start and completion. They
  are columns of `test_results`. A row per event would triple the row count, and measuring a
  duration would need a self-join.
- **Data quality alerts.** Refused rows are in `rejected_records`. An unusual *rate* of them
  is an anomaly, stored in `detected_anomalies` with the category `rejection_rate`.

Its third suggestion, a table of operational metrics, became the two tables of totals. Triggers on
`test_results` keep them up to date in the same transaction, and nothing else may write to them.
[ADR 0013](adr/0013-daily-totals.md) explains why.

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
| `daily_workload` | 30.4 ms | 7.9 ms, times | 2.0 ms, 40 MB |
| `department_throughput` | 28.6 ms | 6.6 ms, times | 0.9 ms, 31 MB |
| `turnaround_distribution` | 30.9 ms | 10.1 ms, times | 4.6 ms, 49 MB |
| `instrument_run_times` | 31.1 ms | 6.9 ms, times | 1.2 ms, 31 MB |
| `open_work` | 30.6 ms | 0.02 ms, open | same index |
| `sample_detail` | 24.2 ms | 0.01 ms, sample (16 MB) | same index |
| `rejections_by_day` | 1.4 ms | none | 0.6 ms, 0.5 MB |
| `yearly_workload` | 222 ms | none | not used by PostgreSQL |

Medians of nine runs over 1,031,367 results (a 132 MB table), using one laboratory and 30
days where the query has filters. Measured on 2026-12-31 on an Apple M3 Pro, with PostgreSQL
18.7 in Docker, default settings, a warm cache and one query at a time. Run
`make benchmark-indexes` to repeat it. All alternatives are in
[index_benchmark.json](../benchmarks/results/index_benchmark.json), dated in UTC.

- **`ix_test_results_times`** is a BRIN index that covers four queries in about 40 kB.
  [ADR 0006](adr/0006-brin-for-time-ranges.md) explains the choice.
- **`ix_test_results_open`** contains only queued and running tests, so it stays tiny however
  much history there is.
- **`ix_test_results_sample`** finds the tests of a sample. PostgreSQL also needs it when a
  sample changes, to check the foreign key.
- **`yearly_workload`** reads every row, so no index helps. The API answers this question from
  `daily_tests`, in about 15 ms.

These are database times for single queries. [PERFORMANCE.md](PERFORMANCE.md) has the latency of the
API under load, and explains why it did not justify a larger index.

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
| `labflow_api` | Read, insert and update rows. Only read the totals | The API, the worker and the commands |

The API cannot delete rows or change tables, so a flaw in it cannot erase the audit trail.

To change the schema, edit the models and then run this from `backend/`:

```bash
uv run --env-file ../.env alembic revision --autogenerate --rev-id 0009 -m "short description"
```

Always read the generated file. Alembic misses changed check constraints and leaves enum
types behind on downgrade. The migration tests catch both.
