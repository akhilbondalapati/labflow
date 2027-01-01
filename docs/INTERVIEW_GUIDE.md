# Interview guide

How LabFlow works and why, as answers to questions that experienced engineers ask. Everything here describes the code as it
is. The links lead to the code, the decision or the measurement.

**Contents:** [In one minute](#in-one-minute) · [Design](#design) · [Ingestion](#ingestion) · [Database](#database) ·
[Anomaly detection](#anomaly-detection) · [Forecasts](#forecasts) · [API and interface](#api-and-interface) ·
[Operation and tests](#operation-and-tests) · [Limits and growth](#limits-and-growth) ·
[Stories worth telling](#stories-worth-telling) · [Numbers to know](#numbers-to-know)

## In one minute

> LabFlow ingests laboratory records, finds out what is unusual, and forecasts the workload of the next week. The data is
> synthetic, from a simulator with queues and failures that I can check my results against. The focus is the engineering
> underneath. A million rows are validated and stored in 75 seconds. An interrupted load continues where it stopped. Every refused
> row is kept with its reason. Alerts come from statistical tests that explain themselves, and I compared them with Isolation Forest,
> which was worse. I missed two of my goals, and I can say why.

**Say how it was made.** LabFlow was developed with an AI assistant, and the repository says so. What an interviewer wants to
know is whether you understand the decisions. This page is for that.

## Design

**What are the parts?**
Four processes and a database. nginx serves the React application and forwards requests to the API. The API answers questions and
accepts files. A worker ingests uploaded files and then runs detection and the forecast. A fourth process updates the schema at the
start, and exits. [Picture](ARCHITECTURE.md#overview)

**Why not microservices?**
The load is one that a single PostgreSQL can handle, and measurements confirmed it. Storing results and updating the audit trail is
one transaction. Across services, it would need distributed coordination. The code is still divided into modules.
[ADR 0001](adr/0001-modular-monolith.md)

**Why this technology?**

| Choice | Reason |
|---|---|
| Python and FastAPI | Analysis and API share one language. Types become validation and documentation |
| PostgreSQL | Transactions, constraints, `COPY`, BRIN indexes, advisory locks and a queue, all in one system |
| SQLAlchemy and psycopg 3 | Composable queries, and direct access to `COPY` where speed counts |
| Synchronous code | NumPy is synchronous, and the database limits concurrency anyway ([ADR 0002](adr/0002-synchronous-database-access.md)) |
| NumPy and SciPy | A score for every place and hour at once. No model library is needed in the application |
| React, TypeScript, TanStack Query | The API's types reach every page, and answers are remembered per filter |
| Docker Compose | One command starts everything, and no cluster has to be operated |

## Ingestion

Code: [backend/app/ingestion](../backend/app/ingestion). Guide: [INGESTION.md](INGESTION.md).

**How does it work, step by step?**

1. The file's SHA-256 checksum is calculated. If a successful run has it, the file is skipped.
2. Rows are read one at a time, so memory does not grow with the file.
3. Each row is validated against the catalog of laboratories, instruments, tests and units.
4. Every 5,000 rows, a batch is compared with what is stored, and written in one transaction.

**What happens to invalid rows?**
They go to `rejected_records` with their exact text, line number and every problem found, as one of 19 reasons. The rest of the batch is
stored. A constraint in the database demands that received = accepted + rejected + duplicates, so no row can disappear. Unusual results
are *not* invalid: the rules ask whether something could have happened, not whether it is normal.

**How do deduplication and idempotency work?** On three levels:

- **File:** the checksum recognises a file that was ingested before.
- **Record:** a known record ID with the same content is a duplicate, also if the time zone or unit is written differently. A later stage of the
  same test, such as queued and then completed, is an update. Anything else is a conflict and is rejected, because nothing
  shows which version is right.
- **Database:** `source_record_id` is unique. If the code above had a bug, the batch would fail instead of storing a row twice.

**What if the process is killed in the middle?**
The position in the file is committed in the same transaction as the rows, so the two cannot disagree. The next start continues after the last complete
batch. A test kills a real load in its fourth batch and compares the result with an undisturbed one.

**How do you know that a run marked "running" is dead?**
Every ingestion holds an advisory lock, which PostgreSQL releases when the connection ends. Whoever gets the lock knows that no
other ingestion exists. No timeout has to be guessed. [ADR 0008](adr/0008-copy-and-resumable-runs.md)

**Why is loading in batches faster?**
A single insert pays for every row: a round trip, parsing, planning and the triggers. Batches share that cost, and `COPY`
also skips parsing SQL: it is one stream of rows.

| 20,000 records | Per second | Without the triggers |
|---|---|---|
| Single inserts | 308 | 1,558 |
| Batched inserts | 708 | 10,676 |
| `COPY` | 14,193 | 19,232 |

Batched inserts profit little today, because the triggers run once per statement and only `COPY` writes a batch with one.

**Why not larger batches?** 20,000 rows are 7% faster than 5,000, but need more memory and lose more work in an interruption.

**What would you do differently if speed were everything?** Drop the composite foreign keys. They take about 40% of the time. The target was
1,000 records per second and the result is 14,033, so correctness was worth more.

## Database

Code: [backend/app/models](../backend/app/models). Guide: [DATABASE.md](DATABASE.md).

**How is the schema organised?**
17 tables in five groups: what exists (laboratories, instruments, tests), what happened (samples, results), totals, ingestion, and analysis.
`test_results` repeats the laboratory, department and arrival time to avoid joins. Composite foreign keys guarantee that the copies are
right. [ADR 0005](adr/0005-guarded-duplicate-columns.md)

**How do indexes help, and which did you choose?**
An index avoids reading rows that do not matter. Finding the tests of one sample takes 0.01 ms instead of 24 ms. For questions about a
month, I planned three B-trees with 81 MB. Measuring showed that one BRIN index of about 40 kB brings 30 ms down to 7 to 10 ms. It
only stores the earliest and latest time of each block range, which works because rows arrive roughly in order of time. B-trees were
faster still, but these queries were already far below the target. [ADR 0006](adr/0006-brin-for-time-ranges.md)

**When does an index not help?**
When everything has to be read. Counting a year took 222 ms, and PostgreSQL ignored the index. Totals per day answer it in 15 ms.

**Why triggers for the totals, and not a materialized view or code?**
With a trigger, no way of changing a result can forget the total. A view is wrong until its next refresh, and a refresh calculates
everything again. The price is 22% more loading time. [ADR 0013](adr/0013-daily-totals.md)

**Why are percentiles not in the totals?** The P95 of a month cannot be calculated from daily P95 values. PostgreSQL packs the durations
into one value, and NumPy finds the exact percentile.

## Anomaly detection

Code: [backend/app/anomaly_detection](../backend/app/anomaly_detection). Guide: [ANOMALY_DETECTION.md](ANOMALY_DETECTION.md).

**How does it work?**
Eight detectors each compare a place with its own past, for every hour. Each uses the test that fits its numbers:

- **Failed or rejected tests** are counts out of a total. An exact binomial test knows that 20 of 40 is far more certain than 2 of 4.
- **Arriving samples** vary more than pure chance, because whole days are busier. A negative binomial distribution allows for that.
- **Run times** have outliers, so the median and the median absolute deviation are used.
- **Outages** ask how likely it is that so many tests in a row started only on other instruments.

An alert needs a score above its threshold *and* an effect that is large enough to matter.

**What was hard?** Baselines that learn the anomaly. With plain averages, one drift raised the "usual" warning rate to 71%, and the next
drift was invisible. Now the usual rate is the median of seven blocks of four days, so a bad week changes few of them.

**How do you know that it does not look ahead?** Tests hide everything after an hour and run the detectors again. Every score up
to that hour must be the same.

**How does Isolation Forest detect anomalies?**
It builds many trees (200 here) that split the data at random. An unusual point is separated from the others after few splits, so its average path through the
trees is short. That becomes its score. It needs no labels and no assumption about the distribution.

**Then why is it not used?**
I compared three versions of it on the same evidence and with the same rules for alerts. The best had an F1 of 0.61, against 0.79. It
finds hours that are *rare*, which is not the same as *bad*. It does not know that a rate from four tests is uncertain. And it can only say that an hour is
unusual, not why. It stays in [benchmarks/](../benchmarks/anomaly_methods.py), so the comparison can be repeated.
[ADR 0011](adr/0011-no-isolation-forest.md)

**How was it evaluated?**
On ten datasets that were generated only after the methods, thresholds and rules were committed. Seeds 1 to 4 were for development. An alert
counts as correct if it names the right place, in time, and if the anomaly can cause it. The 95% interval, 0.74 to 0.82, comes from
drawing the datasets again 2,000 times.

**Why did you miss 0.90?**
Of 70 missed anomalies, 66 show only as a higher count, for a few hours, often at quiet places. I calculated how many of the anomalies someone could find
who knows the exact place, time and usual rate: 175 of 245, as many as LabFlow. Even without one false alarm, that
would be an F1 of 0.83. Larger simulated anomalies would have met the goal, but the sizes were fixed before the detectors existed.

## Forecasts

Code: [backend/app/forecasting](../backend/app/forecasting). Guide: [FORECASTING.md](FORECASTING.md).

**How is a forecast made?**
The current level times the usual pattern of a week. The pattern is the average of each weekday over 26 weeks. The level compares recent days with
that pattern, and a day loses half its weight after seven days. [model.py](../backend/app/forecasting/model.py) has 34 lines. It is made for 108 series:
everything, each laboratory, department, instrument and test category.

**Where do the intervals come from?**
From the method's own errors, without assuming a distribution (split conformal prediction). I make the forecast that would have been made on
each past day, and take the size that 90% of the errors of the last eight weeks stayed below. On reserved data, the intervals
contained 90 to 94%. Poisson intervals, the simple alternative, contained only 54% of the daily totals of tests.

**Why not a stronger model?**
SARIMA, Holt-Winters and gradient boosting were within 1% of it on ordinary data. The simulated demand is a weekly pattern with slow
growth and noise, so there is nothing more to learn. I also tested a sudden drop of 30%. There, averages of all weeks fail, and
Holt-Winters is 4% better than my choice. I would switch if demand changed often. [ADR 0012](adr/0012-simple-forecast.md)

**Is a MAPE of 5.4% good?**
By itself it says little, because repeating last week already gives 7.2%. The better numbers are 24% less error than that, and a limit of 5.0% for
somebody who knows the planned demand. For small places the error is above 20%, and no method could avoid it.

**How do you prevent leakage?** Each backtest uses only earlier days, and a test changes later days and checks that no earlier forecast moves.
The simulator is a separate project that the backend cannot import, and the answer key is in another folder. [ADR 0004](adr/0004-separate-simulator.md)

## API and interface

Code: [backend/app/api](../backend/app/api), [frontend/src](../frontend/src). Guides: [API.md](API.md), [INTERFACE.md](INTERFACE.md).

**How does FastAPI expose the endpoints?**
A route is a Python function with typed parameters. FastAPI checks the request against the types, answers 422 with the name of a wrong parameter,
and describes everything as OpenAPI. Routes that use the database are ordinary functions, which FastAPI runs in threads. They take a
connection from a pool and read in one read-only snapshot, so the numbers of an answer agree while a file is being ingested.

**What happens when the database is slow or gone?** Every wait has a limit: 5 seconds for a connection from the pool, 3 to connect, 10 for a
query. The answer is then 503 with a code, not a stuck thread. `/health` does not ask the database, so an outage does not restart
healthy containers. `/ready` does.

**How do types reach the frontend?** They are generated from the API's description. CI fails if the files are out of date, so a changed answer
cannot break a page unnoticed.

**How are large files uploaded?** The API stores the file, adds a row with the status `pending` and answers 202. The worker polls that table. I did not
need Redis, because the table already had the states and cannot disagree with itself about what is done.
[ADR 0015](adr/0015-upload-queue.md)

**Where is the state of the filters?** Only in the address. Sharing, reloading and the back button then work without code.
[ADR 0014](adr/0014-filters-in-the-address.md)

**There is no login. Is that not a hole?** It only listens on this computer. But a browser on it also runs other people's pages. With DNS rebinding, such
a page could have read everything. The API therefore refuses unknown host names, and a test tries the attack in a real browser. For
a network, it would need a login and TLS. [SECURITY.md](SECURITY.md)

## Operation and tests

**How does Docker make it reproducible?**
The versions of Python, Node and PostgreSQL are set, and all packages are locked. The images are built in two steps, so the tools for building
are not in the result. Health checks give the order: database, migration, then API and worker. Programs run as ordinary users without special rights.

**What does GitHub Actions do?** Six jobs for every pull request and for `main`:

| Job | Checks |
|---|---|
| backend | Formatting, lint, types, and tests against a real PostgreSQL, with at least 85% coverage |
| simulation | The same for the simulator |
| frontend | Generated types, lint, types, tests, production build |
| containers | The whole stack starts, restarts with its data, and ingests a file |
| end to end | 48 tests in a real browser |
| audit | Known vulnerabilities of all dependencies |

**How do you test something like this?** With an independent second opinion. The simulator writes an answer key, and the pipeline must agree with it on all
189,202 rows. Every metric is calculated again in plain Python and compared. Databases and processes are really stopped. And I
planted bugs to see whether the tests notice, because 99% coverage only says that lines were run.

**Why are failed browser tests not repeated?** A test that passes only the second time has found something.

## Limits and growth

**What are the limits?** The data is simulated and easier than reality. F1 and questions about full years missed their targets.
Detection works by the hour, not live. One file is ingested at a time. There is no login. [The full list](../README.md#limitations)

**How would it grow?** In the order in which limits appear: remember answers about long periods, run several API processes, a read
replica for analytics, a lock per laboratory for parallel ingestion, and partitions at tens of millions of rows. None of this is built, because no
measurement asks for it. [More](ARCHITECTURE.md#if-it-had-to-grow)

**What would you do first with real data?** Look at it. Volumes, failure rates and anomaly sizes here are judgements. Thresholds would have to be
chosen again, and holidays would need a place in the forecast.

## Stories worth telling

- **The slow run that was a bug.** One of three benchmark runs took 56 seconds instead of 11. Blaming the computer would have been easy. PostgreSQL had planned
  its foreign key checks while the tables were nearly empty, and kept reading whole tables for every new row. A test now counts
  the rows that are read. [More](BENCHMARKS.md#ingestion)
- **The index that was not the answer.** The dashboard was slow, and my own notes said "add a B-tree". `EXPLAIN ANALYZE` showed that finding
  the rows took 8 to 10 ms and calculating took up to 110 ms. Less calculation took the slowest endpoint from 377 to 84 ms. [More](PERFORMANCE.md#what-was-slow-and-what-helped)
- **Results that were too bad to be true.** The first Isolation Forest was terrible. That would have suited me, but a mistake in scaling its scores was the
  reason. I fixed it before the comparison, because beating a broken opponent proves nothing. [More](adr/0011-no-isolation-forest.md)
- **The scanner that found one of twelve.** An accessibility scanner called the pages nearly perfect. Using them with the keyboard, on a narrow
  screen and with high contrast showed eleven more problems, such as a focus that vanished with a button. [More](INTERFACE.md#accessibility)
- **The demo that raised false alarms.** Following my own README on a new copy gave five alerts about an event that never happened. Detection was right: the
  demo files used record numbers that belonged to other tests. Only trying it as a stranger showed that.

## Numbers to know

| | |
|---|---|
| Ingestion | 1,047,403 records in 74.6 s, 14,033 per second, 113 MB of memory |
| API, P95 of the slowest endpoint | 84 ms for a month with 10 clients, 250 ms for a year with one |
| Detection | F1 0.79, precision 0.87, recall 0.71. Best Isolation Forest 0.61, z-score 0.52 |
| Forecast, all samples per day | MAPE 5.4%, 24% less error than last week's numbers, intervals contain 92% |
| Tests | 845 backend, 63 simulator, 103 interface, 48 end to end. 99% backend coverage |
| Where measured | One laptop (Apple M3 Pro), PostgreSQL in Docker with 4 CPUs, no network |
