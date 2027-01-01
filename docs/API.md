# API

Endpoints under `/api/v1`. All of them only read, except the upload. With the stack running, <http://127.0.0.1:8001/docs> lists
every parameter and response field.

The API only answers to the names in `LABFLOW_ALLOWED_HOSTS`, by default those of this computer. Others get 421
([SECURITY.md](SECURITY.md)).

| Endpoint | Answers |
|---|---|
| `/analytics/filters` | Which laboratories, departments and test categories exist, who offers them, and which days have data |
| `/analytics/overview` | The main figures of a period |
| `/analytics/throughput` | Arrived, completed, failed and open tests per hour or day |
| `/analytics/turnaround-times` | How long tests took, by group and as a histogram |
| `/analytics/utilization` | How busy each instrument was, and how often its tests failed |
| `/analytics/data-quality` | Accepted and rejected rows per day, and the reasons |
| `/anomalies`, `/anomalies/{id}` | Alerts of the latest detection run, and one alert with its evidence |
| `/forecasts` | The next seven days, and how the forecasts of the last four weeks turned out |
| `/forecasts/evaluation` | How accurate the forecasts are, for each kind of place |
| `/instruments` | Instruments with their laboratory and department |
| `/samples`, `/samples/{code}` | Samples, and one sample with all its tests |
| `/performance/database` | How many rows each table has, its size, and how fast files were ingested |
| `/performance/response-times` | How long the latest requests to each endpoint took |
| `/performance/benchmarks` | Results of the benchmarks with their goals and conditions |
| `/ingestion/jobs`, `/ingestion/jobs/{id}`, `/ingestion/jobs/{id}/errors` | Ingested files, one file, and its rejected rows |

```bash
curl "http://127.0.0.1:8001/api/v1/analytics/overview?laboratory=LAB-01&start_date=2026-06-01&end_date=2026-06-07"
```

## Filters

All analytics endpoints accept `start_date`, `end_date`, `laboratory`, `department` and
`instrument`. All except data quality also accept `test_category`.

- **Days are UTC days, and both dates are included.** Without dates, the answer covers the last 30
  days that have data, because the simulated data does not end today. The response states the
  period it used. A period may have at most 366 days.
- **Mistakes are errors, not empty answers.** An unknown code or a misspelled parameter gives 422
  and names the parameter. An empty answer would look like a quiet laboratory.

`/anomalies` filters by place, day of detection, `category`, `severity` and `active`. Without dates
it covers everything. An alert for a whole department is not listed under its instruments. `detector`
says up to when the data was checked, and is null if `make detect` was never run.
[ANOMALY_DETECTION.md](ANOMALY_DETECTION.md) explains the categories.

`/anomalies/{id}` adds `series`: what was observed and expected in every hour from a week before the alert to
a day after it, with the score. Values are null where nothing was measured.

## Forecasts

`/forecasts` answers for everything together, or for one `laboratory`, `department`, `instrument` or
`test_category`. `group_by` gives one series for each of them. `measure` is `tests` or `samples`.

- **`past` and `forecast` have the same shape:** a day, the prediction with its interval, and the
  `actual` number. `actual` is counted when you ask, so it appears as soon as the data is there. It
  is null for a day that is not over.
- **`status` is `insufficient_history`** if a place has less than 56 days of data.
- **Combinations without forecasts are errors**, such as a department with a test category.
- `run` says which data the forecast knew, and is null if `make forecast` was never run.

[FORECASTING.md](FORECASTING.md) explains the method and the accuracy measures.

## Uploading a file

```bash
curl --data-binary @records.csv --header "Content-Type: application/octet-stream" "http://127.0.0.1:8001/api/v1/ingestion/jobs?name=records.csv"
```

The body is the file itself, and the ending of `name` says how to read it. The answer comes before the
file is ingested. Ask for `/ingestion/jobs/{id}` to follow it.

| Status | Meaning |
|---|---|
| 202 | Queued. The answer is the new job, and `Location` is its address |
| 200 | Known already. The answer is the earlier job, and nothing will change |
| 400 | Empty, or cut off |
| 413 | Larger than the limit, 250 MB by default |
| 415 | Another content type. [ADR 0015](adr/0015-upload-queue.md#what-a-request-may-do) explains why it matters |
| 422 | Unknown ending, or a name that cannot be a file name |
| 507 | The disk would have less than 1 GB left |

## What the metrics mean

| Metric | Definition |
|---|---|
| Arrived | Accepted tests, on the day they arrived |
| Completed, failed | Tests that ended that way, on the day they ended |
| Samples processed | Samples with at least one test that ended in the period |
| Turnaround | From arrival to completion, for completed tests only. A failed test delivers no result |
| Waiting, processing | The two parts of turnaround, before and after the start |
| Backlog | Tests that had arrived but not ended at one moment |
| Utilization | Time with at least one test running, divided by the length of the period |
| Error rate | Failed / (completed + failed) |
| Acceptance rate | Accepted / (accepted + rejected). Duplicates are neither |

Some of these are easy to get wrong:

- **Backlog is known for the past.** It follows from the stored times, so no snapshots are needed.
  At midnight it is almost empty. `throughput?interval=hour` shows how it grows during the day.
- **Runs that overlap are not added up.** Some instruments run several tests at once, and the sum
  of their durations could exceed 24 hours a day. The time ranges are merged instead. Utilization
  is therefore the share of time in use, not the share of capacity.
- **A test that is still running is left out of utilization**, because its end is not known.
- **A waiting test has no instrument.** With an instrument filter, `waiting` and the backlog of
  `throughput` are null instead of zero.
- **Rejected rows are counted once per file**, by the last complete run of that file. Otherwise
  `--again` would count them twice. A corrected version is another file, so rows that are still wrong in it
  count again.
- **Some rejected rows are too damaged to place.** `unattributed` reports how many might belong to
  the answer, so that the rate is not trusted more than it deserves.
- **An instrument or laboratory without any tests is listed with zeros.** An instrument that is
  down for a week should not disappear from the list.

## Performance

- **`/performance/response-times` covers up to 1,000 of the latest requests to each endpoint** since the API started, up to
  the moment the answer is ready to be sent. The network and the browser are not included. A
  restart begins again.
- **`/performance/benchmarks` reads the files that were built into the image.** A part is null if its benchmark has no
  valid result. [ADR 0016](adr/0016-benchmark-results.md) explains why these are files.

## Limits

- **Lists have pages.** `limit` is 50 by default and 200 at most. Send `next_after` back as
  `after` to continue. It is null on the last page. Pages are found by key, not by offset, so late
  pages are as fast as early ones and new rows do not shift them.
- **Throughput has at most 5,000 points.** A larger request gets 422 with advice.
- **`raw` is cut at 2,000 characters** in the list of rejected rows, and `raw_truncated` says so.

## Errors

Errors have the shape described in [ARCHITECTURE.md](ARCHITECTURE.md#api-request-lifecycle).

| Status | Code | Meaning |
|---|---|---|
| 404 | `not_found` | No such sample, job or alert |
| 422 | `validation_error` | `details` names each parameter that is wrong |
| 503 | `database_unavailable` | The database is gone or too busy. Trying again may help |
| 503 | `query_timeout` | Over 10 seconds. A shorter period may help |

[PERFORMANCE.md](PERFORMANCE.md) shows how long answers take.

Each response is calculated in one read-only snapshot, so its numbers agree with each other even
while a file is being ingested.

## Types for the frontend

`make types` writes the API's description to `frontend/openapi.json` and generates
`frontend/src/types/schema.ts` from it. Both files are committed. A backend test fails if the first
no longer matches the API, and a CI step fails if the second no longer matches the first. A changed
response therefore cannot reach the frontend unnoticed.

## How the numbers were checked

A test simulates 20 days, ingests them, and calculates every metric a second time in plain Python
from the source file and the simulator's answer key. It does this for nine combinations of filters
and shares no code or SQL with the API. The rejected rows are the exception: they are read from the
database, where a [different test](INGESTION.md#how-it-was-checked) compares them with the answer
key. Smaller tests cover the edges, such as midnight, overlapping runs and damaged rows.
