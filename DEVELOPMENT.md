# Development log

Read this first in every session. The full specification is in [SPEC.md](SPEC.md).

## Current state

- **Finished:** Sessions 1 to 4: foundation, data generator, database schema, validation and quarantine
- **Next:** Session 5, bulk loading, idempotency and benchmarks, [issue 4](https://github.com/akhilbondalapati/labflow/issues/4). Not started, needs Akhil's go-ahead.
- **Branch:** `feat/ingestion`, with a pull request into `main`. Start Session 5 from `main` once it is merged.

## Roadmap

| Session | Milestone | Issue | State |
|---|---|---|---|
| 1 | Repository, containers, API and frontend skeleton, CI | | Done |
| 2 | Synthetic data generator | [1](https://github.com/akhilbondalapati/labflow/issues/1) | Done |
| 3 | Database schema and migrations | [2](https://github.com/akhilbondalapati/labflow/issues/2) | Done |
| 4 | Extraction, validation, quarantine | [3](https://github.com/akhilbondalapati/labflow/issues/3) | Done |
| 5 | Bulk loading, idempotency, ingestion benchmarks | [4](https://github.com/akhilbondalapati/labflow/issues/4) | Next |
| 6 | Analytics API | [5](https://github.com/akhilbondalapati/labflow/issues/5) | |
| 7-8 | Anomaly detection and evaluation | [6](https://github.com/akhilbondalapati/labflow/issues/6) | |
| 9 | Workload forecasting | [7](https://github.com/akhilbondalapati/labflow/issues/7) | |
| 10 | API performance | [8](https://github.com/akhilbondalapati/labflow/issues/8) | |
| 11-12 | Product interface | [9](https://github.com/akhilbondalapati/labflow/issues/9) | |
| 13 | Large-scale benchmarks | [10](https://github.com/akhilbondalapati/labflow/issues/10) | |
| 14 | End-to-end tests, accessibility, security | [11](https://github.com/akhilbondalapati/labflow/issues/11) | |
| 15 | Portfolio documentation | [12](https://github.com/akhilbondalapati/labflow/issues/12) | |

## Performance targets

Only test coverage has been measured properly. The pipeline has processed the default dataset
of 189,202 rows, but throughput stays empty until Session 5 benchmarks it.

| Metric | Target | Measured |
|---|---|---|
| Records processed | 100,000+ | |
| Ingestion throughput | 1,000+ records/s | |
| Analytical API P95 latency | < 200 ms | |
| Anomaly detection F1 | ≥ 0.90 | |
| Seven-day forecast MAPE | < 15% | |
| Backend test coverage | ≥ 85% | 99% of the backend so far |

## Decisions

Recorded decisions are in [docs/adr](docs/adr): one service and one database, synchronous
database access, TypeScript 6 with ESLint, a separate simulator project, guarded duplicate
columns, a BRIN index for time ranges, and a catalog that records cannot extend.

Additions to the specification:

- **mypy in strict mode**, because Ruff does not check types.
- **Vitest** for component tests now. Playwright follows in Session 14, when there are
  workflows to test end to end.
- **GitHub Actions pinned to commit hashes**, because a tag can be moved.

Proposals for later sessions, not decided yet:

- **Session 5:** resume at `ingestion_runs.last_line`, and decide what happens to a run that a
  killed process left as `running`. Holding the ingestion lock proves that nobody is working
  on it.
- **Session 5:** the million-row dataset has eight laboratories, and the catalog lists three.
- **Session 5:** one run of the default dataset took 17 s, of which Python used 5 s. Most of
  the time is therefore spent on the inserts, which is where COPY should help.
- **Session 5:** run ingestion in a worker that claims jobs from PostgreSQL, instead of
  adding Redis.
- **Session 5:** measure what the four composite foreign keys cost on insert.
- **Session 10:** precompute daily totals. Counting a full year of a million results takes
  about 270 ms, and no index helps.
- **Session 6:** generate the frontend's TypeScript types from the OpenAPI schema. They are
  written by hand today, so the two sides can drift apart.
- **Sessions 7-8:** score detection over several seeds, since one can be lucky. Choose a
  minimum anomaly size before seeing results, because 23 of the 98 default anomalies affect
  fewer than 10 records. Report scores with and without it.
- **Session 9:** report forecasts mainly as improvement over seasonal naive, which already
  reaches about 8% error on total daily volume. The 15% target alone proves little.

## Conventions

- Branches are `feat/...`, `fix/...`, `perf/...` or `docs/...`, merged by pull request.
- Commits follow Conventional Commits. Each one is a working change.
- Run `make check` before pushing. Integration tests fail, rather than skip, without a
  database.

## Known limitations

- The API has no authentication. All ports are bound to loopback, so do not expose the stack
  to a network.
- Rows can only be deleted by the database owner. That is deliberate, but it means there is no
  retention or cleanup feature.
- Backend tests replace their databases, so two test runs against one server at the same time
  would collide.
- Node.js 25 prints an engine warning because Vitest supports 24 and 26. CI and the
  containers use 24.
- The repository has no license yet, so by default others may not reuse the code.
- The simulated period ends at midnight, when laboratories are quiet, so the final backlog is
  only a few records. A live backlog display will need a cutoff during the day.

## Session log

### Session 4, 2026-12-27

Added the ingestion pipeline: readers for CSV, JSON Lines and JSON arrays, validation with 19
reasons, duplicate handling, quarantine, a catalog and a command line. On the default dataset
it agrees with the answer key on all 189,202 rows, including the reason for each rejection.
The backend has 308 tests.

Decided here: unknown codes are rejected (ADR 0007), the first version of a conflicting record
or sample wins, and a record may progress from queued to completed.

Eight bugs were planted one at a time to test the tests. Seven were caught, and the eighth led
to a new test for numbers cut at a buffer boundary. Writing tests also found a real bug: a JSON
array cut off after a complete record blamed that record.


### Session 3, 2026-12-27

Added 13 tables, two reversible migrations, and a `migrate` service that runs before the API.
The API now uses its own role, which cannot delete rows or change tables. The backend has 150
tests. Every constraint has at least one, and every index must serve a named query.

Two things to remember. Alembic's draft typed `sample_id` as a 32-bit integer although it
refers to a 64-bit key, so generated migrations must be read. And the indexes that were
planned turned out not to be worth their size once they were measured (ADR 0006).

If your `.env` is older than this session, copy the new values from `.env.example`.

### Session 2, 2026-12-27

Built the simulator in `simulation/`: demand, a capacity-limited queue, measurements, eight
kinds of operational anomaly, twelve kinds of record fault, and a separate answer key. It has
61 tests with 99% coverage. The default dataset has 189,202 rows. On an Apple M3 Pro it takes
about 2 seconds, and a million rows take about 10 seconds and 550 MB of memory.

The main safeguard is a small validator in the tests that shares no logic with the generator
and agrees with the answer key on every row. Seven deliberate bugs were introduced one at a
time, and the tests caught all of them. `test_output_matches_the_recorded_checksum` fails if
the data ever changes, because later results would then not be comparable.

### Session 1, 2026-12-27

Built the API skeleton, status page, Compose environment, CI and documentation. The backend
has 32 tests and the frontend has 12. Also checked by hand: stopping and restarting
PostgreSQL and the API while the stack ran, and the status page at desktop and mobile width.

Worth remembering: the log tests first read an empty stream, which let a "password is not
logged" test pass without checking anything. A test that something is absent must also prove
that it looked in the right place.
