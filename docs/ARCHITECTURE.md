# Architecture

This page describes what exists today. Planned components are listed in
[DEVELOPMENT.md](../DEVELOPMENT.md) and are added here when they are built.

## Overview

LabFlow is a modular monolith: one FastAPI service, one PostgreSQL database and one React
frontend. [ADR 0001](adr/0001-modular-monolith.md) explains why.

```mermaid
flowchart LR
    browser[Browser] -->|"127.0.0.1:8081"| web["web<br/>nginx + React bundle"]
    web -->|"/api, /health, /ready"| api["api<br/>FastAPI + Uvicorn"]
    api -->|"labflow_api role<br/>rows only"| db[("db<br/>PostgreSQL 18")]
    api -->|"uploaded files"| uploads[("uploads<br/>shared folder")]
    uploads --> worker["worker<br/>ingests, then analyses"]
    worker -->|"labflow_api role"| db
    migrate["migrate<br/>runs once, then exits"] -->|"owner role"| db
```

The browser only ever calls its own origin, and nginx (or Vite in development) forwards API
paths. The API therefore needs no CORS configuration. It refuses requests for other host names
([ADR 0017](adr/0017-allowed-hosts.md)). [SECURITY.md](SECURITY.md) describes what protects the system.

The API starts only after `migrate` has brought the schema up to date. Tables, constraints,
indexes and roles are described in [DATABASE.md](DATABASE.md).

## Synthetic data

```mermaid
flowchart LR
    plan["Plan<br/>anomalies, reagent batches"] --> lab["Simulate<br/>demand, queues, measurements"]
    lab --> damage["Damage<br/>duplicates, bad fields, late rows"]
    damage --> source[("source/<br/>what LabFlow ingests")]
    damage --> truth[("ground_truth/<br/>answer key")]
    truth -.->|"evaluation only"| evaluation["Model and pipeline evaluation"]
```

The generator is a separate Python project that the API cannot import.
[ADR 0004](adr/0004-separate-simulator.md) explains why, and
[SIMULATION.md](SIMULATION.md) covers how it works.

## Ingestion

Ingestion is a command, `python -m app.ingestion`, that shares the backend's code and models
but not the API process. It connects with the same restricted role, so it can add and update
rows but never delete them.

Uploaded files take the same path. The API stores the file and adds a `pending` run, and the worker, a second
process with the same image, does the rest. The table of runs is the queue
([ADR 0015](adr/0015-upload-queue.md)). [INGESTION.md](INGESTION.md) describes the steps and rules.

## Analytics

[analytics.py](../backend/app/analytics.py) calculates every metric when it is asked for
([ADR 0009](adr/0009-metrics-on-request.md)). Counts per day and time in use come from totals that
triggers keep up to date ([ADR 0013](adr/0013-daily-totals.md)), and everything else from the results
themselves. [PERFORMANCE.md](PERFORMANCE.md) has the response times, and [BENCHMARKS.md](BENCHMARKS.md) all other measurements.
Their results are files in the repository, which become part of the API's image
([ADR 0016](adr/0016-benchmark-results.md)). The routes in
[api/](../backend/app/api) check the parameters and never contain SQL for metrics.
[API.md](API.md) defines the metrics and explains how the frontend's types are generated.

## Anomaly detection

`make detect` runs [anomaly_detection/](../backend/app/anomaly_detection) as a separate process:

1. `observations.py` reads the results as arrays, in one snapshot.
2. `detectors.py` calculates a score for every place and hour.
3. `alerts.py` joins the hours of one anomaly and explains it in words.
4. `store.py` adds new alerts and follows up the known ones.

Requests only read what is stored. [ANOMALY_DETECTION.md](ANOMALY_DETECTION.md) describes the
methods, and [ADR 0010](adr/0010-statistical-detectors.md) the reasons.

## Forecasting

`make forecast` runs [forecasting/](../backend/app/forecasting) as another separate process:

1. `history.py` counts tests and samples per day for every place, in one snapshot.
2. `model.py` turns one series of counts into seven numbers.
3. `backtest.py` repeats that for every past day, which gives the accuracy and the intervals.
4. `store.py` stores a run, unless nothing changed since the last one.

Requests read the stored forecasts and count what really happened. [FORECASTING.md](FORECASTING.md)
describes the method and its accuracy, and [ADR 0012](adr/0012-simple-forecast.md) the reasons.

## Interface

The React application only shows what the API answers. The filters live in the address
([ADR 0014](adr/0014-filters-in-the-address.md)), TanStack Query remembers the answers, and Recharts
draws them. [INTERFACE.md](INTERFACE.md) describes the pages.

## API request lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant M as Middleware
    participant R as FastAPI route
    participant P as Connection pool
    C->>M: request, optional X-Request-ID
    M->>M: accept a safe ID or generate one
    M->>M: refuse other hosts (421)
    M->>R: run the route in a worker thread
    R->>P: check out a connection
    P-->>R: rows, or an error within a time limit
    alt success or expected error
        R-->>M: JSON body or error envelope
    else unexpected exception
        R-->>M: exception
        M->>M: log the traceback, build a 500 envelope
    end
    M-->>C: response with X-Request-ID
    M->>M: write one JSON access log line
```

- **Errors** always have the shape `{"error": {code, message, details, request_id}}`. The
  request ID in a user's error message finds the matching log lines.
- **Every database wait has a limit**: pool checkout (5 s), connecting (3 s) and each
  statement (10 s). A slow database causes 503 responses, not a pile-up of stuck threads.
- **Each request reads one snapshot** in a read-only transaction, so an ingestion that runs at the
  same time cannot change the numbers halfway through an answer.
- **Sessions use UTC**, so timestamps never depend on the server's locale.

## Liveness and readiness

| Endpoint | Question | Uses the database | When it fails |
|---|---|---|---|
| `/health` | Is the process running? | No | The container should be restarted |
| `/ready` | Can it serve requests? | Yes | Traffic should stop until it recovers |

If liveness checked the database, a database outage would also restart healthy API
containers. Successful probes are logged at DEBUG level so they do not drown real traffic.

## Tests

| Level | What it proves | Command |
|---|---|---|
| Simulator | The data and its answer key belong together | `make test` |
| Backend | Rules, metrics and recovery, most of it against a real PostgreSQL | `make test` |
| Components | What each page does with every kind of answer | `make test` |
| End to end | The containers, nginx, the worker and a real browser work together | `make e2e` |

The end-to-end tests ([frontend/e2e](../frontend/e2e)) start a second stack with an empty database. They upload a file through
the page and compare the counts with the answer key, follow the main workflows, check accessibility and security, and
finally stop the database, the API and the worker one after another. Nothing is simulated except a few failed answers.
A test also fails if the browser reports an error that it did not expect, and no test is repeated until it passes.

## Configuration

Settings come from `LABFLOW_*` environment variables and are validated at startup
([config.py](../backend/app/core/config.py)). The database URL has no default, so a
misconfigured service stops at once. Passwords are kept out of validation errors and logs,
and tests check both.
