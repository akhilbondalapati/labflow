# Development log

Read this first in every session. The full specification is in [SPEC.md](SPEC.md).

## Current state

- **Finished:** all 15 sessions of the plan. The [README](README.md) says what was built and measured.
- **Next:** nothing is planned. Ideas are under [Proposals](#decisions), and each needs Akhil's go-ahead.
- **Branch:** `docs/portfolio`, with a pull request into `main`.

## Roadmap

| Session | Milestone | Issue | State |
|---|---|---|---|
| 1 | Repository, containers, API and frontend skeleton, CI | | Done |
| 2 | Synthetic data generator | [1](https://github.com/akhilbondalapati/labflow/issues/1) | Done |
| 3 | Database schema and migrations | [2](https://github.com/akhilbondalapati/labflow/issues/2) | Done |
| 4 | Extraction, validation, quarantine | [3](https://github.com/akhilbondalapati/labflow/issues/3) | Done |
| 5 | Bulk loading, idempotency, ingestion benchmarks | [4](https://github.com/akhilbondalapati/labflow/issues/4) | Done |
| 6 | Analytics API | [5](https://github.com/akhilbondalapati/labflow/issues/5) | Done |
| 7 | Statistical anomaly detection | [6](https://github.com/akhilbondalapati/labflow/issues/6) | Done |
| 8 | Isolation Forest and evaluation | [6](https://github.com/akhilbondalapati/labflow/issues/6) | Done |
| 9 | Workload forecasting | [7](https://github.com/akhilbondalapati/labflow/issues/7) | Done |
| 10 | API performance | [8](https://github.com/akhilbondalapati/labflow/issues/8) | Done |
| 11 | Operations and analytics pages | [9](https://github.com/akhilbondalapati/labflow/issues/9) | Done |
| 12 | Ingestion, anomaly and forecast pages | [9](https://github.com/akhilbondalapati/labflow/issues/9) | Done |
| 13 | Large-scale benchmarks, system performance page | [10](https://github.com/akhilbondalapati/labflow/issues/10) | Done |
| 14 | End-to-end tests, accessibility, security | [11](https://github.com/akhilbondalapati/labflow/issues/11) | Done |
| 15 | Portfolio documentation | [12](https://github.com/akhilbondalapati/labflow/issues/12) | Done |

## Performance targets

Measured locally on an Apple M3 Pro. [BENCHMARKS.md](docs/BENCHMARKS.md) has the charts, conditions and limits.

| Metric | Target | Measured |
|---|---|---|
| Records processed | 100,000+ | 1,047,403 |
| Ingestion throughput | 1,000+ records/s | 14,033 records/s over a million records |
| Analytical API P95 latency | < 200 ms | 84 ms at the slowest endpoint, for a month with 10 clients. **Missed for a full year:** 250 ms with one client, [more](docs/PERFORMANCE.md) |
| Anomaly detection F1 | ≥ 0.90 | **Missed:** 0.79 (0.74 to 0.82), see [why](docs/ANOMALY_DETECTION.md#why-not-090) |
| Seven-day forecast MAPE | < 15% | 5.4% (5.2 to 5.7) for all samples per day, [more](docs/FORECASTING.md#results) |
| Backend test coverage | ≥ 85% | 99% |

## Decisions

Recorded decisions are in [docs/adr](docs/adr): one service and one database, synchronous
database access, TypeScript 6 with ESLint, a separate simulator project, guarded duplicate
columns, a BRIN index for time ranges, a catalog that records cannot extend, COPY with
resumable runs, metrics calculated on request, one statistical test for each kind of
anomaly, no Isolation Forest, one simple forecast for every place, totals per day kept by
triggers, filters in the address, uploads that wait in PostgreSQL for a worker, benchmark
results as files in the repository, and a check of the host name instead of a login.

Additions to the specification:

- **mypy in strict mode**, because Ruff does not check types.
- **Vitest** for component tests, and Playwright for the whole system.
- **GitHub Actions pinned to commit hashes**, because a tag can be moved.

Proposals, not decided yet:

- **Answers about a full year** take 0.25 s for the overview and turnaround times, and over a second
  with ten clients. If the dashboard offers years, remember answers until the next ingestion.
- **Dependencies:** Dependabot could suggest updates by itself. It would open pull requests regularly, so this is
  Akhil's decision.
- **Detectors:** the workload detector could compare itself with a z-score, which raised fewer false
  alarms, and queue alerts could need a second reason. Either needs new evaluation seeds, because
  101 to 110 have been seen.
- **Forecasts:** Holt-Winters is the first candidate if demand changes often, because it was 4% better
  after a sudden drop. Judging it needs new seeds, because 201 to 210 have been seen.

## Conventions

- Branches are `feat/...`, `fix/...`, `perf/...` or `docs/...`, merged by pull request.
- Commits follow Conventional Commits. Each one is a working change.
- Run `make check` before pushing, and `make e2e` after changing the interface, containers or nginx. Integration tests
  fail, rather than skip, without a database.
- Run `make screenshots` after changing how a page looks, on a stack that was filled as in the [demo](docs/DEMO.md).

## Known limitations

- The API has no authentication. All ports are bound to loopback, so do not expose the stack
  to a network. [SECURITY.md](docs/SECURITY.md) lists the accepted risks.
- Nobody has tried the interface with a screen reader, and only Chromium is tested.
- Rows can only be deleted by the database owner. That is deliberate, but it means there is no
  retention or cleanup feature.
- The worker analyses with the default settings. If it stops between ingestion and analysis, run `make detect`
  and `make forecast`, or upload another file.
- Data quality counts every file that was received, so rows that are still wrong in a corrected file count again.
- Response times on the performance page are kept in the memory of one API process and are gone after a restart.
- Backend tests replace their databases, so two test runs against one server at the same time
  would collide.
- Node.js 25 prints an engine warning because Vitest supports 24 and 26. CI and the
  containers use 24.
- The repository has no license yet, so by default others may not reuse the code.
- The simulated period ends at midnight, when laboratories are quiet, so the number of open tests at the
  end is small. The operations page therefore shows it by the hour.

## Session log

### Session 15, 2027-01-01

Rewrote the README, and added the [demo](docs/DEMO.md), the [interview guide](docs/INTERVIEW_GUIDE.md), screenshots that
`make screenshots` takes from a running stack, and the missing diagrams of detection and forecasting.

The README was followed twice on new copies of the repository, the first time with empty caches for packages. All counts were the same as
in the documentation, and both evaluations of the models gave the same numbers in every digit.

Found by being a stranger to the project:

- **Changing the port did not work.** The README said that it could be changed in `.env`, but only the containers
  followed. `make ingest` would have written to whatever database listened on the old port. All addresses now follow from `DB_PORT`.
- **The demo raised false alarms.** The seven files of `make data-week` used about 50 record numbers that belonged to other tests in the
  default dataset. They were rejected as conflicts, and five alerts followed. The files have numbers of their own now. All four
  events that were simulated in that week are reported.

If your `.env` is older than this session, it still works. To change a port, copy the new lines from `.env.example`.


### Session 14, 2027-01-01

Added 48 end-to-end tests (`make e2e`), which run in a real browser against a second stack with an empty database, also in
CI. They compare an upload with the answer key, and stop the database, the API and the worker for real. `make audit` looks
up known vulnerabilities. [SECURITY.md](docs/SECURITY.md) has the findings of the security review.

Decided here (ADR 0017): the API only answers to allowed host names, because DNS rebinding let any website read and upload.
A test does this with a real browser.

Found by using the keyboard, not by the scanner: axe found one of twelve accessibility problems. After a click on a link, the
page stayed scrolled down and the focus stayed in the menu. Three buttons lost the focus when they were used, and values that
were read from a chart were never announced. The first attempt at announcing them did not work either, because the chart
library hides its readout, and a test showed that. Two pages were too wide at 400% zoom.

A full disk would have stopped PostgreSQL, so uploads now leave 1 GB free.

37 bugs were planted one at a time. The tests caught 34. One had no effect, because Chromium restores the position after
going back by itself, and one was covered by another rule, so the redundant one was removed. The third did not
repeat the original defect, and was caught once it did.

### Session 13, 2026-12-31

Measured ingestion with 10,000 to a million records, with processor time and storage, and the API with empty caches.
Six charts are drawn from the saved results (`make charts`), and the new page **Performance** shows the same results next
to what the running system does. [BENCHMARKS.md](docs/BENCHMARKS.md) is the overview.

Decided here (ADR 0016): results stay files in the repository, and the API remembers recent response times in its
memory, without Prometheus.

Found by not ignoring a slow run: one of three runs with small batches took 56 seconds instead of 11. PostgreSQL kept
plans for its foreign key checks that it had made while the tables were nearly empty, and read all samples for every new
result. A folder of small daily files had the same problem with the default settings. It is fixed, a test counts the rows
that are read, and ingestion was measured again. That series is about 5% slower than the one before. Alternating runs showed
that the fix is not the reason, so it is the computer, and the later series is the one that is reported.

Both evaluations of the models were repeated and gave the same numbers. An early version of the page counted no requests,
because routes are known without their prefix. A test found that. On a phone, the table of goals hid whether they were met.

51 bugs were planted one at a time. The tests missed ten, among them wrong intervals and a wrong scale of the bars. After
more tests, they catch all.

### Session 12, 2026-12-30

Added the pages for ingestion, anomalies and forecasts, and a page for each alert and each ingested file. Files
can be uploaded: the API queues them, and a new `worker` service ingests them and then runs detection and the
forecast. Migration 0008 stores the hours around each alert, so its page can show observed against expected.

Decided here (ADR 0015): the table of ingestion runs is the queue, without Redis. The upload accepts only a
content type that other sites cannot send without permission.

Found by trying it, not by tests: sending the same rejected rows again raised 116 false alerts, so detection now
counts such a row once. A refused upload only said "The request is invalid", and file names were broken
into single letters on a phone. The upload was tried through nginx with files of 260 MB (refused) and 220 MB. The
worker was killed in the middle of a file and continued with the right counts. While it ingested a million rows,
the slowest 5% of analytics answers went from 16 to 52 ms.

33 bugs were planted one at a time. The tests caught 31, and the other two after more tests.

### Session 11, 2026-12-30

Added the operations and analytics pages, with shared filters, a table and a CSV download for every chart, and
loading, empty and error states for each part.

Decided here (ADR 0014): the filters live only in the address. `/analytics/filters` now says which departments
offer a test category, so the interface does not offer combinations that do not exist.

Found by looking at the pages, not by tests: Tailwind had left out chart colors that it thought were unused, so
two lines and most of the heatmap were invisible. The production build was also run behind nginx, because its
security policy could have blocked the charts, and with the API stopped.

29 bugs were planted one at a time. The tests caught 27, and the other two after more tests.

### Session 10, 2026-12-30

Added a load test for the API (`make benchmark-api`), committed with its first results before anything
was changed. With ten clients asking about a month, the slowest P95 fell from 377 to 84 ms, and the API
answers 363 instead of 99 requests per second.

Decided here (ADR 0013): tests per day and time in use come from two tables that triggers maintain
(migration 0007). Percentiles stay exact. PostgreSQL packs the durations and NumPy does the rest. No
index was added, because reading the rows was never the slow part.

The price is ingestion, which fell from 18,396 to 13,857 records per second.

Found on the way: the same question about utilization could get two answers that differed in the last
digit, because floats were added up in no fixed order. 331 answers were compared between the old and
the new code.

21 bugs were planted one at a time. The tests caught 15. Two more needed new tests, one was only tried against
the wrong tests at first, and the other three only cost speed.

### Session 9, 2026-12-29

Added seven-day forecasts for 108 series (`make forecast`), `/api/v1/forecasts` and
`/api/v1/forecasts/evaluation`, and a comparison of ten methods (`make benchmark-forecasts`). Migration
0006 stores runs, series and daily forecasts. On ten reserved datasets, the daily total of samples has a
MAPE of 5.4%, 24% less error than repeating last week, and intervals that contain 90 to 94%.

Decided here (ADR 0012): a smoothed level times a weekday pattern, because SARIMA, Holt-Winters and
gradient boosting were no better on ordinary data. statsmodels is a development dependency only.

The simulator never changes its demand suddenly, so a second scenario removes 30% of the tests from one
day on. Without it, the average of all weeks would have won, and it fails completely after such a
change. In that scenario, Holt-Winters is 4% better than LabFlow, and for the overall total LabFlow is
worse than repeating last week. Nothing was changed after seeing this.

51 bugs were planted one at a time. The tests caught 44, and 50 after more tests were added. The last
one is harmless.

### Session 8, 2026-12-29

Compared the detectors with Isolation Forest (three versions) and four classical methods, on ten
datasets that were generated only after everything was final. LabFlow has an F1 of 0.79, the best
forest 0.61 and the best classical method 0.52. The target of 0.90 is missed. About 0.83 would be possible
for someone who knows where to look and never raises a false alarm.

Decided here (ADR 0011): Isolation Forest is not used, and scikit-learn stays out of the application.
The detectors did not change.

Found on the way: the first forest results were too poor to be true. Most hours look the same, so the
usual deviation of its scores was zero, and every unusual hour got the highest score. This was fixed
before the reserved data existed.

Bugs were planted in the scoring one at a time, before the reserved data was used. The tests caught
15 of the first 22, and all 24 after more tests were added. One round had to be repeated because a
test was already failing.

### Session 7, 2026-12-28

Added eight statistical detectors, `make detect`, and `/api/v1/anomalies` with an explanation for
each alert. Migration 0005 adds the end of an alert, outages as a category, and when a model last
ran.

Decided here (ADR 0010): one fitting test for each kind of anomaly, exact probabilities for counts,
and a second condition on the size of the effect. The rules of the evaluation were written down
before it exists.

Found on the way: baselines absorbed earlier anomalies, which made later ones invisible, and new
instruments raised alerts for having no past. Both are fixed and tested. Thresholds were chosen on
seeds 1 to 4 and then left alone.

26 bugs were planted one at a time. The first 17 were caught, 8 more after adding tests for them.
The last one has no effect alone, because a second condition covers it.

### Session 6, 2026-12-27

Added 12 read-only endpoints under `/api/v1`: six for analytics, and six for instruments, samples
and ingestion jobs. The frontend's types are now generated from the API, and CI fails if they are
stale. Rejected rows store their instrument (migration 0004).

Decided here (ADR 0009): metrics are calculated on request, and overlapping runs are merged for
utilization. Unknown codes and misspelled filters are errors. Days are UTC days.

The main test calculates every metric a second time from the source file, without SQL. Its only
disagreement was its own mistake: it took the day from a time in another time zone. 20 bugs were
planted one at a time, and the tests caught all of them.

`openapi-typescript` accepts only TypeScript 5 as a peer. An override in `package.json` gives it
version 6, and the output was compared and is identical.

### Session 5, 2026-12-27

Loading now uses COPY, interrupted runs continue, and ingestion has a benchmark. A million
records take 57 s, and the counts match the answer key. The backend has 319 tests.

Decided here (ADR 0008): new rows are copied straight into their tables, a staging table is used
only for updates, and the composite foreign keys stay although they take about 40% of the time.
A file that cannot be read no longer stops the other files of its folder.

A test cuts off a real load in the middle of a batch and compares the outcome with an
undisturbed one. It found a bug on its first run: after a lost connection, a failing rollback hid
the original error. Of 13 bugs planted one at a time, 12 were caught. The thirteenth, forgetting
the working time of earlier attempts, led to one more assertion.

Alembic again left out a new check constraint, so the generated migration was completed by hand.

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
