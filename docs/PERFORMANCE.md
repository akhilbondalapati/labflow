# API performance

**In short:** on a year with a million results, 95% of the answers about a month arrive within 84 ms
at the slowest endpoint, with ten clients asking without a pause. The target was 200 ms. Before
this work, the slowest needed 377 ms. A full year still misses the target: 0.22 to 0.25 s for one
client at the two slowest endpoints, and 0.7 to 1.0 s for ten.

## Results

P95 in milliseconds, for questions about 30 days:

| Endpoint | 10 clients, before | 10 clients, now | 30 clients, now |
|---|---|---|---|
| Overview | **377** | 73 | 148 |
| Turnaround times | **333** | 84 | 164 |
| Forecasts | **308** | 47 | 133 |
| Utilization | **208** | 28 | 135 |
| Throughput by day and department | **206** | 36 | 156 |
| Throughput by hour | 184 | 66 | 172 |
| Throughput by day | 177 | 24 | 138 |
| Data quality | 145 | 36 | 128 |
| Filters | 130 | 25 | 143 |
| Samples of a day | 126 | 31 | 116 |
| Anomalies | 73 | 26 | 105 |
| Latest samples | 73 | 21 | 126 |
| **Requests per second, all together** | 99 | 371 | 367 |

More than 200 ms is bold. None of the requests failed. With 30 clients, the server is as busy as with
ten, so requests wait for each other. The highest P99 is then 214 ms, for throughput by hour.

P95 in milliseconds, for questions about a full year:

| Endpoint | 1 client, before | 1 client, now | 10 clients, before | 10 clients, now |
|---|---|---|---|---|
| Overview | 1,216 | 223 | 3,951 | 682 |
| Turnaround times | 1,916 | 250 | 5,957 | 994 |
| Utilization | 545 | 19 | 1,994 | 126 |
| Throughput by day and department | 391 | 23 | 1,207 | 128 |
| Throughput by day | 324 | 15 | 1,046 | 91 |
| Data quality | 151 | 23 | 450 | 140 |

"Before" was measured on 2026-12-30, and "now" on 2026-12-31. P50, P99 and each round are in [api_benchmark.json](../benchmarks/results/api_benchmark.json) and
[api_benchmark_before.json](../benchmarks/results/api_benchmark_before.json).

## What was slow, and what helped

`EXPLAIN ANALYZE` showed that finding and reading the rows of a month takes about 8 to 10 ms. The rest,
up to 110 ms per query, went into sorting, merging and counting them. **Another index would therefore have saved
little.** There had to be less to calculate.

| Question | Before | Now | Before, year | Now, year |
|---|---|---|---|---|
| Tests per day | 17 ms | 1.0 ms | 202 ms | 15 ms |
| Time in use per instrument | 40 ms | 0.3 ms | 494 ms | 3.8 ms |
| Turnaround times per department | 41 ms | 16 ms | 545 ms | 88 ms |

These are database times, one query at a time, from `EXPLAIN ANALYZE`. The median of nine runs.

1. **Totals per day.** `daily_tests` counts arrived, completed and failed tests per day, place and kind
   of test. `instrument_days` has the time each instrument was in use. Together they take 10 MB.
   [ADR 0013](adr/0013-daily-totals.md) explains how they stay correct.
2. **Percentiles outside the database.** The P95 of a month cannot be calculated from daily P95
   values, so the individual durations are needed. PostgreSQL used to sort them. Now it packs them
   into one value, and NumPy finds the percentiles. The result is still exact.
3. **Fewer parallel workers.** PostgreSQL started helpers even for short queries, which cost more than
   they saved. A higher `parallel_setup_cost` allowed about 14% more requests per second and changed
   nothing for a year. Turning off JIT compilation was tried too, and made no clear difference.

**The price is slower ingestion.** Keeping the totals up to date adds about 22% to the time for a
million records ([numbers](INGESTION.md#speed)). A file whose rows are spread over a whole year is the
worst case: about 0.9 s more per batch of 5,000.

## The first answer after a restart

Median time of an answer about a month, for one client. What is in memory differs:

| Question | Nothing | Files, but not PostgreSQL's memory | Everything |
|---|---|---|---|
| Overview | 68 ms | 57 ms | 52 ms |
| Turnaround times | 60 ms | 57 ms | 48 ms |
| Data quality | 27 ms | 23 ms | 23 ms |
| Utilization | 23 ms | 16 ms | 15 ms |
| Throughput by day and department | 23 ms | 19 ms | 17 ms |
| Throughput by day | 21 ms | 14 ms | 14 ms |

An empty cache therefore costs little. Before each measurement, PostgreSQL's pages are removed from its own memory, and
in the first column from the file cache of Docker's Linux too. macOS may still keep parts of the virtual disk, so a real
restart of the computer could be slower.

## Method

- **Load:** each client sends its next request as soon as it has an answer. Ten clients therefore mean
  ten requests at any time, which is far more than ten people looking at a dashboard.
- **Questions:** all kinds are mixed in random order. A third ask about everything, a third about
  a laboratory, and a third about a department of one. Months end on random days of the year.
- **Amount:** three rounds with 180 requests per kind for a month, 60 with one client, and
  18 to 36 for a year. The P95 of a year is therefore rough. Each round starts with other random
  numbers, and all of them are reported. A warm-up before is not counted.
- **Data:** 1,015,144 results of eight laboratories, loaded through the real pipeline.
- **Rules came first.** The target was tied to a month and ten clients before anything was optimized,
  and the benchmark with its first results was committed before the changes.
- **Computer:** Apple M3 Pro. The API (one process) and the clients run on the host, PostgreSQL 18.7 in
  Docker with 4 CPUs and default settings. Data is in memory. This is a local measurement without
  a network. A deployed system would give other numbers.

`make benchmark-api` repeats it in about five minutes.

## Are the answers still the same?

- 331 questions were answered by the old and the new code on the million results. The numbers are the same,
  except for 71 decimals that moved by one in the last digit.
- That difference is a **bug that the benchmark found.** The old code added up fractions of minutes in
  no fixed order, so the same question about utilization could give 0.1 minutes more or less. Whole seconds are
  added up now.
- The totals are tested against a calculation in plain Python, while results are added, changed and
  deleted at random.

## Limits

- **Long periods with everything in them stay slow**, because 16 MB of durations or sample numbers
  have to be sent to the API. Remembering answers until the next ingestion would be the next step, if
  people really look at whole years.
- **Hourly throughput, and utilization for one test category,** still read every result of the period.
