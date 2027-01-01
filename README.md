# LabFlow

[![CI](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml/badge.svg)](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml)

LabFlow turns the raw records of laboratory instruments into something a laboratory manager can act on. It ingests
files with a million rows, keeps every row it refuses together with the reason, raises an alert when an instrument or
a department behaves unusually, and forecasts the workload of the next seven days.

![An alert: tests on one instrument suddenly take twice as long as expected](docs/screenshots/alert.png)

> **All data is synthetic.** LabFlow is an engineering project. It has not been clinically validated and must not be used
> for clinical decisions.

[Problem](#the-problem) · [Results](#measured-results) · [How it works](#how-it-works) · [Run it](#run-it) ·
[Tradeoffs](#tradeoffs) · [Limitations](#limitations) · [Documentation](#documentation)

## The problem

A laboratory produces thousands of records a day, from many instruments. Three things go wrong:

- **Records are damaged.** They arrive twice, late, or with impossible times. A pipeline that drops them silently
  makes every later number wrong, and nobody notices.
- **Trouble shows late.** An instrument that slowly gets slower looks normal every single day.
- **Work arrives in waves.** Staff and reagents have to be planned before the samples are there.

## What it does

| | |
|---|---|
| ![Operations page](docs/screenshots/operations.png) | ![Ingestion page](docs/screenshots/ingestion.png) |
| **Operations.** Throughput, turnaround times, open tests, utilization and active alerts, compared with the period before | **Ingestion.** Upload files and follow them. Every row is accepted, rejected with a reason, or counted as a duplicate |
| ![Forecast page](docs/screenshots/forecasts.png) | ![Performance page](docs/screenshots/performance.png) |
| **Forecasts.** The next seven days with a 90% interval, next to how earlier forecasts turned out | **Performance.** Benchmarks against the goals that were set beforehand, met or missed |

There are also pages for [analytics](docs/screenshots/analytics.png), for each alert and for each ingested file. Filters are part
of the address, so every view can be shared. Every chart is also a table and a CSV file.
[The interface guide](docs/INTERFACE.md) describes all of it, and [the demo](docs/DEMO.md) walks through it in ten minutes.

## Measured results

The goals were set before anything was measured. Two were missed, and the linked pages explain why.

| Goal | Target | Measured | Raw results |
|---|---|---|---|
| Ingestion speed, [a million records](docs/INGESTION.md#speed) | 1,000 per second | **14,033 per second** | [JSON](benchmarks/results/ingestion_benchmark.json) |
| Response time, P95 of the slowest endpoint, [a month, 10 clients](docs/PERFORMANCE.md) | below 200 ms | **84 ms** (377 ms before the work on it) | [JSON](benchmarks/results/api_benchmark.json), [before](benchmarks/results/api_benchmark_before.json) |
| The same for a full year, one client | below 200 ms | **Missed: 250 ms** | [JSON](benchmarks/results/api_benchmark.json) |
| Seven-day forecast, [error of all samples per day](docs/FORECASTING.md#results) (MAPE) | below 15% | **5.4%**, and 24% less error than repeating last week | [JSON](benchmarks/results/forecast_evaluation.json) |
| Anomaly detection, [F1](docs/ANOMALY_DETECTION.md#how-good-it-is) | 0.90 | **Missed: 0.79**. The best Isolation Forest reached 0.61 | [JSON](benchmarks/results/anomaly_evaluation.json) |
| Backend test coverage | 85% | **99%** | [CI](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml) |

Everything was measured **locally** on a laptop (Apple M3 Pro, PostgreSQL in Docker with 4 CPUs). LabFlow is not deployed
anywhere, so there are no numbers for that. Detection and forecasts were scored on synthetic datasets that were generated only
after the methods were final. They say nothing about real laboratories. [BENCHMARKS.md](docs/BENCHMARKS.md) has charts,
conditions and limits.

![Ingestion speed by file size, way of writing and batch size](docs/charts/ingestion.svg)

## How it works

```mermaid
flowchart LR
    files["CSV, JSON or<br/>JSON Lines files"] --> pipeline["Ingestion<br/>validate, compare, COPY"]
    pipeline -->|accepted| results[("PostgreSQL<br/>results and daily totals")]
    pipeline -->|refused| quarantine[("Rejected rows<br/>with reasons")]
    results & quarantine --> detection["Anomaly detection<br/>eight statistical tests"]
    results --> forecast["Forecast<br/>level × weekday pattern"]
    detection --> alerts[("Alerts")]
    forecast --> days[("Next seven days")]
    results & quarantine & alerts & days --> api["REST API<br/>FastAPI"]
    api --> web["Interface<br/>React"]
```

**Ingestion.** Rows are read one at a time, checked against 19 reasons for rejection, compared with what is stored, and
written with `COPY` in batches of 5,000. A batch, its rejected rows and the position in the file are one transaction. An
interrupted file therefore continues where it stopped, and sending a file twice changes nothing.
[More](docs/INGESTION.md)

**Database.** 17 tables in PostgreSQL. Constraints are the last line of defence: the database itself checks that received =
accepted + rejected + duplicates, and the API's role cannot delete anything. Indexes were chosen by measuring: one of
40 kB is fast enough in place of the three that were planned, with 81 MB. [More](docs/DATABASE.md)

**Anomaly detection.** One fitting statistical test for each kind of trouble, such as an exact binomial test for failure rates.
An alert needs two things: it is not chance, and it is large enough to matter. Each one explains itself in a sentence. Tests prove
that no detector looks ahead. Isolation Forest was evaluated and was worse, so it is not used. [More](docs/ANOMALY_DETECTION.md)

**Forecasts.** The current level times the usual pattern of a week, for 108 series. Intervals come from the method's own past
errors. SARIMA, Holt-Winters and gradient boosting were no better on ordinary data. [More](docs/FORECASTING.md)

**API.** Typed endpoints with FastAPI. Each answer reads one snapshot, every wait has a limit, and errors have one format. The
frontend's types are generated from it. [More](docs/API.md)

**Synthetic data.** A separate simulator with queues, instrument failures and damaged records. It writes an answer key that
LabFlow cannot read, so the results can be checked. [More](docs/SIMULATION.md)

[ARCHITECTURE.md](docs/ARCHITECTURE.md) shows how the parts are connected.

## Run it

You need Docker with Compose, Make, and [uv](https://docs.astral.sh/uv/), which also installs Python. This was tried on macOS,
and CI runs it on Ubuntu.

```bash
git clone https://github.com/akhilbondalapati/labflow.git
cd labflow
cp .env.example .env
make up
```

Then fill it with half a year of synthetic data, about 189,000 records. This takes about a minute:

```bash
make data
make ingest
make detect
make forecast
```

| | |
|---|---|
| Application | <http://127.0.0.1:8081> |
| API documentation | <http://127.0.0.1:8001/docs> |
| PostgreSQL | `127.0.0.1:5433` |

If a port is taken, change it in `.env` before `make up`. A second copy on the same computer also needs another
`COMPOSE_PROJECT_NAME`, because containers and data are named after it. `make down` stops everything and keeps the data.

**See it react to new data:** `make data-week` writes the following seven days to `data/week`. Upload the files at
<http://127.0.0.1:8081/ingestion>, and new alerts and a new forecast appear. [The demo](docs/DEMO.md) explains what to look for.

## Develop and test

You also need Node.js 24.

```bash
make setup
make check
make e2e
```

| Level | Tests | What it proves |
|---|---|---|
| Backend | 845 | Rules, metrics and recovery, most of it against a real PostgreSQL |
| Simulator | 63 | The data and its answer key belong together |
| Interface | 103 | What each page does with every kind of answer |
| End to end | 48 | A real browser, the containers and the worker together, including outages and accessibility |

`make check` runs the first three with linting, type checks and the production build. `make e2e` starts a second stack of its own,
so your data stays as it is. `make help` lists all commands. To see whether the tests notice mistakes, bugs were planted one at a
time in most sessions. [DEVELOPMENT.md](DEVELOPMENT.md#session-log) says which were missed.

## Tradeoffs

| Decision | Gained | Given up |
|---|---|---|
| [One service and one database](docs/adr/0001-modular-monolith.md) | One thing to run, and transactions across everything | Parts cannot be scaled separately |
| [Keep foreign keys while loading](docs/adr/0008-copy-and-resumable-runs.md) | The database refuses contradictory rows | About 40% of the loading time |
| [Daily totals kept by triggers](docs/adr/0013-daily-totals.md) | Answers about a month are 3 to 7 times as fast | Loading a million records takes 22% longer |
| [PostgreSQL as the queue for uploads](docs/adr/0015-upload-queue.md) | No second system to run or keep in step | One file at a time |
| [Statistical tests, no Isolation Forest](docs/adr/0011-no-isolation-forest.md) | Better F1, and alerts that explain themselves | Only the kinds of trouble somebody thought of |
| [A simple forecast](docs/adr/0012-simple-forecast.md) | Can be recalculated by hand, under a second for all | 4% more error than Holt-Winters after a sudden change |
| [A check of the host name, no login](docs/adr/0017-allowed-hosts.md) | Safe on one computer, without accounts | Must not be reachable from a network |

All 17 decisions are in [docs/adr](docs/adr).

## Limitations

- **Simulated data is easier than reality.** It has no holidays, seasons, staff shifts or urgent samples.
- **Two goals were missed:** F1 of 0.90, and 200 ms for questions about a full year.
- **Some anomalies are not found.** 71% of them are, and 87% of the alerts are correct. Short bursts at quiet places look like chance.
- **Detection runs on what is stored,** with one value per hour. It is not a live alarm.
- **There is no login and no TLS,** so it must stay on one computer. [SECURITY.md](docs/SECURITY.md) lists the accepted risks.
- **Nobody has tried it with a screen reader,** and only Chromium is tested.

## Built with

| Part | Technology | Why |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic, SQLAlchemy, psycopg 3 | Types become validation and documentation, and psycopg offers `COPY` |
| Database | PostgreSQL 18, Alembic | Transactions, constraints, `COPY` and BRIN indexes in one place |
| Analysis | NumPy, SciPy | All hours of all places are calculated at once |
| Interface | React, TypeScript, Vite, Tailwind CSS, TanStack Query, Recharts | The API's types reach every page |
| Quality | pytest, mypy, Ruff, Vitest, Playwright, axe, ESLint, GitHub Actions | |

**How it was made:** LabFlow was developed with an AI assistant, Claude Code, in 15 sessions from a
[written specification](SPEC.md). Commits say so, and [DEVELOPMENT.md](DEVELOPMENT.md) records what was decided, measured and got
wrong in each session.

## Documentation

| To understand | Read |
|---|---|
| The whole system | [Architecture](docs/ARCHITECTURE.md), [decision records](docs/adr), [interview guide](docs/INTERVIEW_GUIDE.md) |
| How to show it | [Demo](docs/DEMO.md) |
| The data | [Synthetic data](docs/SIMULATION.md), [ingestion](docs/INGESTION.md), [database](docs/DATABASE.md) |
| The analysis | [Anomaly detection](docs/ANOMALY_DETECTION.md), [forecasting](docs/FORECASTING.md) |
| The product | [API](docs/API.md), [interface](docs/INTERFACE.md), [security](docs/SECURITY.md) |
| The speed | [Benchmarks](docs/BENCHMARKS.md), [API performance](docs/PERFORMANCE.md) |
| The work | [Development log](DEVELOPMENT.md), [specification](SPEC.md) |
