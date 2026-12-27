# LabFlow

[![CI](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml/badge.svg)](https://github.com/akhilbondalapati/labflow/actions/workflows/ci.yml)

A laboratory data engineering and operational analytics platform, built in stages. When
complete, LabFlow will ingest high-volume laboratory records, quarantine invalid ones with
a reason, detect abnormal instrument and workflow behaviour, and forecast workload seven
days ahead.

All data is synthetic. LabFlow is an engineering project. It has not been clinically
validated and must not be used for clinical decisions.

## Status

The foundation is in place: a FastAPI service, a PostgreSQL database, a React frontend that
shows live system status, a containerised environment and CI. Data generation, ingestion,
analytics and models are not built yet. [DEVELOPMENT.md](DEVELOPMENT.md) has the roadmap.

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

## Develop

You also need [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
make setup
make check
```

`make check` runs linting, type checks, all tests and the production build. `make help`
lists the other commands.

## Stack

| Part | Technology |
|---|---|
| API | Python 3.12, FastAPI, Pydantic, SQLAlchemy, psycopg 3 |
| Database | PostgreSQL 18 |
| Frontend | React, TypeScript, Vite, Tailwind CSS, TanStack Query |
| Quality | pytest, mypy, Ruff, Vitest, ESLint, GitHub Actions |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Decision records](docs/adr)
- [Development log and roadmap](DEVELOPMENT.md)
- [Full specification](SPEC.md)
