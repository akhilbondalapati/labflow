# API performance

**In short:** on a year with a million results, 95% of the answers about a month arrive within 84 ms
at the slowest endpoint, with ten clients asking without a pause. The target was 200 ms. Before
this work, the slowest needed 377 ms. A full year still misses the target: 0.24 to 0.25 s for one
client at the two slowest endpoints, and 1.0 to 1.3 s for ten.

## Results

P95 in milliseconds, for questions about 30 days:

| Endpoint | 10 clients, before | 10 clients, now | 30 clients, now |
|---|---|---|---|
| Overview | **377** | 77 | 164 |
| Turnaround times | **333** | 84 | 192 |
| Forecasts | **308** | 42 | 138 |
| Utilization | **208** | 29 | 137 |
| Throughput by day and department | **206** | 33 | 142 |
| Throughput by hour | 184 | 66 | 164 |
| Throughput by day | 177 | 26 | 134 |
| Data quality | 145 | 43 | 141 |
| Filters | 130 | 26 | 129 |
| Samples of a day | 126 | 33 | 149 |
| Anomalies | 73 | 25 | 114 |
| Latest samples | 73 | 23 | 145 |
| **Requests per second, all together** | 99 | 363 | 356 |

More than 200 ms is bold. None of the requests failed. With 30 clients, the server is as busy as with
ten, so requests wait for each other. The P99 of turnaround times is then 256 ms.

P95 in milliseconds, for questions about a full year:

| Endpoint | 1 client, before | 1 client, now | 10 clients, before | 10 clients, now |
|---|---|---|---|---|
| Overview | 1,216 | 238 | 3,951 | 957 |
| Turnaround times | 1,916 | 254 | 5,957 | 1,309 |
| Utilization | 545 | 20 | 1,994 | 116 |
| Throughput by day and department | 391 | 20 | 1,207 | 130 |
| Throughput by day | 324 | 14 | 1,046 | 94 |
| Data quality | 151 | 23 | 450 | 149 |

P50, P99 and each round are in [api_benchmark.json](../benchmarks/results/api_benchmark.json) and
[api_benchmark_before.json](../benchmarks/results/api_benchmark_before.json).

## What was slow, and what helped

`EXPLAIN ANALYZE` showed that finding and reading the rows of a month takes about 8 to 10 ms. The rest,
up to 110 ms per query, went into sorting, merging and counting them. **Another index would therefore have saved
little.** There had to be less to calculate.

| Question | Before | Now | Before, year | Now, year |
|---|---|---|---|---|
| Tests per day | 22 ms | 1.3 ms | 201 ms | 15 ms |
| Time in use per instrument | 46 ms | 0.3 ms | 502 ms | 3.9 ms |
| Turnaround times per department | 42 ms | 16 ms | 542 ms | 89 ms |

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

`make benchmark-api` repeats it in about four minutes.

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
- **An empty cache** was not measured. The first question after a restart is slower.
