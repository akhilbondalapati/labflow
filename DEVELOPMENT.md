# Development log

Read this first in every session. The full specification is in [SPEC.md](SPEC.md).

## Current state

- **Finished:** Session 1, foundation (2026-12-27)
- **Next:** Session 2, synthetic data generator, [issue 1](https://github.com/akhilbondalapati/labflow/issues/1). Not started, needs Akhil's go-ahead.
- **Branch:** `feat/foundation`, with a pull request into `main`. Start Session 2 from `main` once it is merged.

## Roadmap

| Session | Milestone | Issue | State |
|---|---|---|---|
| 1 | Repository, containers, API and frontend skeleton, CI | | Done |
| 2 | Synthetic data generator | [1](https://github.com/akhilbondalapati/labflow/issues/1) | Next |
| 3 | Database schema and migrations | [2](https://github.com/akhilbondalapati/labflow/issues/2) | |
| 4 | Extraction, validation, quarantine | [3](https://github.com/akhilbondalapati/labflow/issues/3) | |
| 5 | Bulk loading, idempotency, ingestion benchmarks | [4](https://github.com/akhilbondalapati/labflow/issues/4) | |
| 6 | Analytics API | [5](https://github.com/akhilbondalapati/labflow/issues/5) | |
| 7-8 | Anomaly detection and evaluation | [6](https://github.com/akhilbondalapati/labflow/issues/6) | |
| 9 | Workload forecasting | [7](https://github.com/akhilbondalapati/labflow/issues/7) | |
| 10 | API performance | [8](https://github.com/akhilbondalapati/labflow/issues/8) | |
| 11-12 | Product interface | [9](https://github.com/akhilbondalapati/labflow/issues/9) | |
| 13 | Large-scale benchmarks | [10](https://github.com/akhilbondalapati/labflow/issues/10) | |
| 14 | End-to-end tests, accessibility, security | [11](https://github.com/akhilbondalapati/labflow/issues/11) | |
| 15 | Portfolio documentation | [12](https://github.com/akhilbondalapati/labflow/issues/12) | |

## Performance targets

None of these has been measured yet.

| Metric | Target | Measured |
|---|---|---|
| Records processed | 100,000+ | |
| Ingestion throughput | 1,000+ records/s | |
| Analytical API P95 latency | < 200 ms | |
| Anomaly detection F1 | ≥ 0.90 | |
| Seven-day forecast MAPE | < 15% | |
| Backend test coverage | ≥ 85% | 100% of the Session 1 code |

## Decisions

Recorded decisions are in [docs/adr](docs/adr): one service and one database, synchronous
database access, and TypeScript 6 with ESLint.

Additions to the specification:

- **mypy in strict mode**, because Ruff does not check types.
- **Vitest** for component tests now. Playwright follows in Session 14, when there are
  workflows to test end to end.
- **GitHub Actions pinned to commit hashes**, because a tag can be moved.

Proposals for later sessions, not decided yet:

- **Session 2:** score anomaly detection over several seeds, since one seed can be lucky.
- **Session 5:** run ingestion in a worker that claims jobs from PostgreSQL, instead of
  adding Redis.
- **Session 6:** generate the frontend's TypeScript types from the OpenAPI schema. They are
  written by hand today, so the two sides can drift apart.
- **Session 9:** report forecasts mainly as improvement over seasonal naive. The data is
  synthetic, so its MAPE depends largely on how much noise the simulator adds.

## Conventions

- Branches are `feat/...`, `fix/...`, `perf/...` or `docs/...`, merged by pull request.
- Commits follow Conventional Commits. Each one is a working change.
- Run `make check` before pushing. Integration tests fail, rather than skip, without a
  database.

## Known limitations

- The API has no authentication. All ports are bound to loopback, so do not expose the stack
  to a network.
- The API connects as the database superuser that the PostgreSQL image creates. Session 3
  should add a role with fewer privileges.
- Node.js 25 prints an engine warning because Vitest supports 24 and 26. CI and the
  containers use 24.
- The repository has no license yet, so by default others may not reuse the code.

## Session log

### Session 1, 2026-12-27

Built the API skeleton, status page, Compose environment, CI and documentation. The backend
has 32 tests and the frontend has 12. Also checked by hand: stopping and restarting
PostgreSQL and the API while the stack ran, and the status page at desktop and mobile width.

Worth remembering: the log tests first read an empty stream, which let a "password is not
logged" test pass without checking anything. A test that something is absent must also prove
that it looked in the right place.
