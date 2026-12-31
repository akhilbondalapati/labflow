# Benchmarks

What was measured, under which conditions, and how to repeat it. The page **Performance** in the application
shows the same results, and what your own installation does right now.

| Goal, set before anything was measured | Target | Measured |
|---|---|---|
| Records ingested in one file | 100,000 | 1,047,403 |
| Ingestion speed, largest file | 1,000 records per second | 14,033 records per second |
| Response time, P95 of the slowest endpoint, a month, 10 clients | below 200 ms | 84 ms |
| The same for a full year, one client | below 200 ms | **Missed:** 250 ms |
| Anomaly detection, F1 | 0.90 | **Missed:** 0.79 |
| Seven-day forecast, MAPE of all samples per day | below 15% | 5.4% |

## Ingestion

![Records per second by file size, way of writing and batch size](charts/ingestion.svg)

The black lines go from the slowest to the fastest of three runs. Speed hardly depends on the size of the file.
COPY is what makes it fast. [INGESTION.md](INGESTION.md#speed) has the numbers and explains the rest.

**One slow run was a bug.** In the first series, one of three runs with 500 rows per batch took 56 seconds
instead of 11. It would have been easy to blame the computer. The cause was in LabFlow:

1. For each new result, PostgreSQL checks that its sample exists. It keeps the plan of that check for the whole session.
2. If PostgreSQL looks at its tables while they are nearly empty, reading the whole table is the best plan.
3. The plan stays while the table grows, so every new row reads all samples again.

It happens when many small batches follow each other. That also means a folder of small daily files, with the default
settings. Ingestion now tells PostgreSQL not to read whole tables. A test counts the rows that are read, because a test
of seconds would be unreliable. The numbers here were measured after the fix, and the three runs now take 10 to 11
seconds. In eight alternating runs each with the default settings, the fix made no difference.

## API

![P95 of each endpoint before and after the work on performance](charts/api.svg)

"Before" is the version before totals per day existed. [PERFORMANCE.md](PERFORMANCE.md) explains what was
slow, what helped, and why a full year still misses the target.

![Time of the first answer with empty and full caches](charts/first-answers.svg)

**Empty caches cost little:** 4 to 17 ms for a month, and 3 to 14 ms for a year. The tables are small, and
a question about a month reads only a part of them.

## Queries

![Query times with and without an index, and with and without precomputed totals](charts/queries.svg)

The scales are logarithmic: each step is ten times as long. Indexes help to find a few rows
([DATABASE.md](DATABASE.md#indexes)). Totals help where many rows have to be counted ([ADR 0013](adr/0013-daily-totals.md)).

## Anomaly detection and forecasts

![F1 of each detection method](charts/anomaly-detection.svg)

![Error of each forecasting method](charts/forecasts.svg)

Both were measured on ten synthetic datasets that were kept aside until everything was final, so they say
nothing about real laboratories. Both evaluations were repeated with the code of 2026-12-31 and gave the same numbers.
[ANOMALY_DETECTION.md](ANOMALY_DETECTION.md) and [FORECASTING.md](FORECASTING.md) explain them.

## Conditions

| | |
|---|---|
| Computer | Apple M3 Pro, 11 cores, 18 GB, on battery |
| PostgreSQL | 18.7 in Docker with 4 CPUs and 5.8 GB, settings of the image |
| Python | 3.12.4 |
| Other load | None that was started on purpose. The load of the computer is saved with each result |

- **Everything is local.** The API, its clients and the database share one computer, and no network is involved.
  LabFlow is not deployed anywhere, so there are no numbers for that.
- **No best runs.** Medians are reported, and the result files have the slowest and the fastest run.
- **Each file names the commit** that was measured, the date in UTC, versions and settings.
- **Processor time** of PostgreSQL is that of its container, so it includes background work.

## Repeat it

```bash
make benchmark
make charts
```

The first takes about 25 minutes and should run while nothing else does. It overwrites the files in
[benchmarks/results](../benchmarks/results). Each part can also run alone, see `make help`. The second draws the charts from them. A test
fails if a chart does not belong to the current results.

## Limits

- **One computer, on battery.** Other hardware changes every speed, and so does the state of this one: two series of the
  ingestion benchmark on the same morning differed by about 5%. The later one is reported, because it has the current code.
- **PostgreSQL runs with default settings**, for example 128 MB of shared memory. Tuning would be a separate question.
- **The million rows still fit in memory.** What happens far beyond that was not measured.
- **"Nothing in memory" is not quite a cold start.** PostgreSQL's memory and the file cache of Docker's Linux are
  emptied, but macOS may still keep parts of the virtual disk.
- **Results depend on the data.** The simulator's laboratories are regular, and real ones may not be.
