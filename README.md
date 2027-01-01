# LabFlow

[![CI](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml/badge.svg)](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml)

A laboratory data engineering and operational analytics platform, built in stages. When
complete, LabFlow will ingest high-volume laboratory records, quarantine invalid ones with
a reason, detect abnormal instrument and workflow behaviour, and forecast workload seven
days ahead.

All data is synthetic. LabFlow is an engineering project. It has not been clinically
validated and must not be used for clinical decisions.

## Status

Built so far:

- **Foundation:** a FastAPI service, PostgreSQL, a React page with live system status, a
  containerised environment and CI.
- **Data generator:** a laboratory simulation with queues, instrument failures and damaged
  records, plus a separate answer key. See [the simulation guide](docs/SIMULATION.md).
- **Database schema:** 17 tables with tested constraints, reversible migrations and indexes
  chosen by measurement. See [the database guide](docs/DATABASE.md).
- **Ingestion:** CSV and JSON files are validated row by row. Unusable rows are kept with a
  reason, and the result is checked against the answer key. An interrupted load continues
  where it stopped. A million records take 75 seconds, about 14,000 per second, on a laptop
  (Apple M3 Pro, PostgreSQL in Docker). See
  [the ingestion guide](docs/INGESTION.md) for details and method.
- **Analytics API:** throughput, turnaround times, backlog, instrument utilization and data
  quality, filtered by date, laboratory, department and instrument. A test recalculates every
  metric independently. See [the API guide](docs/API.md).
- **API performance:** with ten clients asking without a pause about a month, out of a year with a million
  results, 95% of the answers take at most 84 ms at every endpoint, on the same laptop. It was up to
  377 ms before the slow queries were found and replaced. The two heaviest questions about a full
  year still miss the target of 200 ms. See [how it was measured](docs/PERFORMANCE.md).
- **Anomaly detection:** eight statistical detectors find outages, slowdowns, error bursts, queues
  and shifted results, and explain each alert in a sentence. Tests prove that no detector looks
  ahead. On ten synthetic datasets that were kept aside, the F1 score is 0.79, against 0.61 for the
  best Isolation Forest and 0.52 for a z-score. The target was 0.90. See [the guide](docs/ANOMALY_DETECTION.md).
- **Workload forecasts:** the next seven days for every laboratory, department, instrument and test
  category, each with a 90% interval. On ten synthetic datasets that were kept aside, the error of the
  daily total is 5.4% (MAPE), and 24% smaller than that of repeating last week. SARIMA, Holt-Winters and
  gradient boosting were no better on ordinary data, so the simple method is used. See
  [the guide](docs/FORECASTING.md).
- **Uploads:** files are queued in PostgreSQL and ingested by a separate worker, so the API stays responsive.
  A killed worker continues where it stopped.
- **Benchmarks:** from 10,000 to a million records, with their spread, conditions and missed goals. They are shown in
  the application and in [the benchmark guide](docs/BENCHMARKS.md).
- **Interface:** operations, analytics, anomalies, forecasts, ingestion and performance. Each alert shows what was observed
  and expected around it. The filters are part of the address, so every view can be shared. Each chart is also a table that can be downloaded, and everything works
  with a keyboard. See [the interface guide](docs/INTERFACE.md).
- **End-to-end tests:** a real browser uploads a file, compares the result with the answer key, follows the main workflows,
  checks accessibility, and sees the database, the API and the worker fail and recover.
- **Security review:** its findings are fixed or documented in [the security guide](docs/SECURITY.md).

The portfolio documentation is still missing. [DEVELOPMENT.md](DEVELOPMENT.md) has the
roadmap.

## Run it

You need Docker with Compose, and Make.

```bash
cp .env.example .env
make up
```

| | |
|---|---|
| Application | <http://127.0.0.1:8081> |
| API documentation | <http://127.0.0.1:8001/docs> |
| PostgreSQL | `127.0.0.1:5433` |

Ports can be changed in `.env`. `make down` stops everything and keeps the data.

## Generate and ingest data

```bash
make data
make ingest
make detect
make forecast
```

The first command writes about 189,000 synthetic records to `data/default/source`. The same
seed always gives the same file. The second loads them into the running database and reports
what was accepted and rejected. The others look for anomalies and forecast the next week. All of them need [uv](https://docs.astral.sh/uv/).

`make data-week` writes seven more daily files to `data/week`. Upload them at <http://127.0.0.1:8081/ingestion>
to see alerts and forecasts change.

## Develop

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
make setup
make check
```

`make check` runs linting, type checks, unit and integration tests and the production build. `make e2e` tests the whole system
in a browser, with a stack of its own, so your data stays as it is. `make help` lists the other commands.

## Stack

| Part | Technology |
|---|---|
| API | Python 3.12, FastAPI, Pydantic, SQLAlchemy, psycopg 3 |
| Database | PostgreSQL 18, Alembic |
| Frontend | React, TypeScript, Vite, Tailwind CSS, TanStack Query, React Router, Recharts |
| Simulation | Python, NumPy |
| Quality | pytest, mypy, Ruff, Vitest, Playwright, axe, ESLint, GitHub Actions |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Database: tables, rules and indexes](docs/DATABASE.md)
- [Ingestion: validation, duplicates, interruptions and speed](docs/INGESTION.md)
- [API: endpoints and what each metric means](docs/API.md)
- [Performance: response times under load, before and after](docs/PERFORMANCE.md)
- [Benchmarks: all measurements with charts, and how to repeat them](docs/BENCHMARKS.md)
- [Interface: pages, filters and states](docs/INTERFACE.md)
- [Security: review, protection and accepted risks](docs/SECURITY.md)
- [Anomaly detection: methods, alerts and evaluation](docs/ANOMALY_DETECTION.md)
- [Forecasting: method, intervals and evaluation](docs/FORECASTING.md)
- [Synthetic data: design and assumptions](docs/SIMULATION.md)
- [Decision records](docs/adr)
- [Development log and roadmap](DEVELOPMENT.md)
- [Full specification](SPEC.md)
