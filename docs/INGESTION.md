# Ingestion

How source files become stored records, and what happens to rows that cannot be used. The code
is in [backend/app/ingestion](../backend/app/ingestion).

## Use it

```bash
make up
make data
make ingest
```

Or upload files on the [ingestion page](http://127.0.0.1:8081/ingestion). `make data-week` writes seven daily
files to `data/week` that follow the default dataset, to try it.

To ingest other files from the command line, run this from `backend/`:

```bash
uv run --env-file ../.env python -m app.ingestion files ../data/small/source
```

It accepts files and folders in CSV, JSON Lines (`.jsonl`) or JSON (`.json`, one array of
records). `--batch-size` sets how many rows are committed together, 5,000 by default.

## Steps

```mermaid
flowchart LR
    file[("Source file")] --> read["Read<br/>one row at a time"]
    read --> validate["Validate<br/>against the catalog"]
    validate --> resolve["Compare<br/>with earlier records"]
    resolve -->|accepted| results[("samples<br/>test_results")]
    resolve -->|duplicate| count["Counted only"]
    read & validate & resolve -->|refused| rejected[("rejected_records")]
```

Each file is one row in `ingestion_runs`, with its name, SHA-256 checksum, times, counts,
attempts and outcome. Rows, rejections and counts of a batch are committed in one transaction,
and the database itself checks that `received = accepted + rejected + duplicates`.

- **Memory does not grow with the file.** Only one batch is held at a time, and a single row
  may have at most 64 KiB. Tests check this for each format.
- **Damage stays local.** In the line-based formats a broken row cannot affect the next one.
  The price is that a quoted CSV value cannot contain a line break. No LabFlow field needs one.
- **A JSON array is less forgiving.** After broken syntax nothing shows where the next record
  starts, so the run fails there. Batches before that point stay stored, and the other files of a
  folder are still ingested. The command then exits with status 1.
- **Files are ingested once.** A file whose checksum belongs to a successful run is skipped,
  so a folder that receives a new file each day can be ingested repeatedly. `--again` starts
  over with a new run, for example after the catalog was extended. It adds no result twice, but
  rows that are still rejected are quarantined again under the new run.
- **A corrected file is a new file.** Rows that are still wrong are rejected again, and data quality counts
  every file that was received. Anomaly detection counts such a row only once, so sending a file again
  raises no alert.
- **One ingestion runs at a time**, enforced by a PostgreSQL advisory lock.

## Uploads

```mermaid
flowchart LR
    page["Ingestion page"] -->|"POST /ingestion/jobs"| api[API]
    api -->|"1. the file"| folder[("Shared folder")]
    api -->|"2. a pending run"| runs[("ingestion_runs")]
    runs --> worker[Worker]
    folder --> worker
    worker -->|"steps above, then<br/>detection and forecast"| db[("PostgreSQL")]
```

The API only receives the file. A worker, the `worker` service of the stack, ingests it with the same code
as the command line. [ADR 0015](adr/0015-upload-queue.md) explains the design.

- **A file may have 250 MB.** `LABFLOW_MAX_UPLOAD_MB` changes that. The size is checked while the file
  arrives, and it is never held in memory.
- **A known file changes nothing.** The answer is then 200 with the earlier job, instead of 202 with a new one. A
  file whose job failed continues in the same job.
- **The worker can stop at any time.** After a restart it continues after the last complete batch. It was
  killed in the middle of 378,404 rows, continued after row 165,000, and the counts were right.
- **Detection and the forecast run once**, after the last waiting file, with their default settings.
- **If a file keeps waiting,** the worker is probably not running. `docker compose ps worker` tells.

Analytics stay available while a large file is ingested. One client asked five endpoints in turn, before and
during the ingestion of a million rows:

| | Answers | Median | P95 | Slowest |
|---|---|---|---|---|
| Worker idle | 620 | 4 ms | 16 ms | 21 ms |
| Worker ingesting | 910 | 9 ms | 52 ms | 167 ms |

Measured once on 2026-12-30, locally on the Apple M3 Pro described [below](#speed), through nginx, with 190,000
results in the database at the start. This shows that they do not block each other. It is not a load test.

## Loading

By the time a batch is written, every conflict is resolved, so its rows are either new or
updates.

- **New rows** go straight into their tables with `COPY`.
- **Updates**, such as a queued test that is now completed, are copied into a temporary
  staging table and applied with one `UPDATE ... FROM`.
- **Unique constraints are the safety net.** If a bug let a repeated record through, the batch
  would fail instead of storing it twice.

`COPY` is not a feature of SQLAlchemy, so [loading.py](../backend/app/ingestion/loading.py)
uses the psycopg connection underneath it. [ADR 0008](adr/0008-copy-and-resumable-runs.md) explains
these choices.

## Interruptions

Run the same command again. An unfinished file continues after its last complete batch, in the
same run, whatever stopped it.

- **The position is part of the batch.** `last_line` is committed in the same transaction as
  the rows, so it can never be ahead of them or behind.
- **A file is recognised by its content.** A repaired file has another checksum and therefore
  starts from its first row. Rows already stored then count as duplicates.
- **A killed process leaves its run marked `running`.** The next ingestion of any file changes
  that to `failed`. It can be sure, because it holds the lock that every ingestion needs.
- **`attempts` and `active_seconds`** show how often a run was started and how long it worked.
  The pause between two attempts is not counted.

A test stops a real load in the middle of its fourth batch, once by killing the process and once
by cutting its database connection. In both cases nothing of that batch is stored, and after
the next run the database has the same content as after an undisturbed load.

After `kill -9`, PostgreSQL may need a moment to notice that the client is gone. Until then a new
ingestion reports that another one is running.

## Validation

The rules ask whether something could have happened, not whether it is normal. A result far
outside its reference range is accepted.

| Reason | Meaning |
|---|---|
| `malformed_row` | Wrong number of columns, broken quotes or broken JSON |
| `invalid_encoding`, `row_too_long` | Not UTF-8 text, or more than 64 KiB |
| `missing_field` | Empty, although the status needs it |
| `unexpected_field` | Filled, although the status rules it out, such as a result for a queued test |
| `invalid_identifier`, `invalid_status`, `invalid_timestamp`, `invalid_number` | Cannot be read as what it should be |
| `unknown_laboratory`, `unknown_department`, `unknown_instrument`, `unknown_test`, `unknown_unit` | Not in the [catalog](../backend/app/ingestion/catalog.toml) |
| `wrong_location` | An instrument, test or reagent batch of another laboratory or department |
| `event_order` | Arrived before collection, or started before arrival |
| `impossible_duration` | A run that ends before it starts, or lasts more than a day |
| `conflicting_duplicate` | The same record ID with different content |
| `sample_conflict` | The same sample with another laboratory, collection or arrival time |

A rejected row keeps its exact text, its line number and every problem found, not only the
first. Its laboratory, department, instrument and time are stored too when they can be read, so
that rejection rates can be followed by place. For a JSON array, the element's number takes
the place of the line. Text that PostgreSQL cannot store is escaped, and a row over the limit
is cut off there.

Some choices that are easy to get wrong:

- **Only an empty value is missing.** `NA` is the code of the sodium test. Tools that read
  `NA` as "not available", as pandas does by default, would lose every sodium result.
- **A time needs a time zone.** Without one, any guess could be hours off, so the row is
  rejected. Everything is stored in UTC.
- **Units are converted only with a factor from the catalog.** `converted_from` records the
  original unit.
- **Reference ranges and categories come from the catalog.** The copies in each row are
  neither compared nor stored.

## Duplicates and conflicts

| A row with a known record ID | Outcome |
|---|---|
| Same content, even in another time zone | Duplicate, skipped |
| The same test at a later stage, such as queued and now completed | Accepted, updates the stored record |
| The same test at an earlier stage | Duplicate, an old snapshot that arrived late |
| Anything else | Rejected as `conflicting_duplicate` |

The first version wins a conflict because nothing in the data shows which one is right. The
other is in quarantine for a person to decide. The same applies to samples: if the first row
of a sample has a plausible but wrong time, the correct ones after it are the ones rejected.

An update counts as accepted, so a test that arrives as queued and later as completed uses two
accepted rows for one stored result. Its `ingestion_run_id` is that of the latest update.

## How it was checked

The simulator writes an answer key that says what should happen to every row
([SIMULATION.md](SIMULATION.md)). The pipeline never sees it. On the default dataset of
189,202 rows, the pipeline agrees with it on every row:

| | Expected | Pipeline |
|---|---|---|
| Accepted | 183,381 | 183,381 |
| Rejected | 4,256 | 4,256, the same lines with the matching reason |
| Duplicates | 1,565 | 1,565 |

The totals of the million-row dataset match its answer key too: 1,015,144 accepted, 23,913
rejected and 8,346 duplicates.

A test repeats this comparison in CI with smaller datasets in all three formats. The simulator
only produces faults it was designed to produce, so agreement shows that the rules are
implemented correctly, not that they cover everything a real laboratory might send. Other
cases, such as progress updates and unknown codes, have tests of their own.

## Speed

A million records take 75 seconds, or 14,033 records per second. The target was 1,000.

| Records | Median time | Records per second | Slowest to fastest run | Peak memory |
|---|---|---|---|---|
| 10,000 | 0.76 s | 13,099 | 12,886 to 13,270 | 112 MB |
| 100,000 | 6.75 s | 14,807 | 14,693 to 14,862 | 113 MB |
| 500,000 | 35.3 s | 14,165 | 13,837 to 14,361 | 114 MB |
| 1,047,403 | 74.6 s | 14,033 | 13,849 to 14,060 | 113 MB |

[BENCHMARKS.md](BENCHMARKS.md#ingestion) shows this as a chart, and explains a bug that one slow run revealed.

It was 18,396 per second on 2026-12-27, before results had totals per day. With and without their triggers, one after
another, the million took 74 and 76 s, and 61 and 62 s: about 22% more time, for answers that are
several times as fast ([ADR 0013](adr/0013-daily-totals.md)).

Speed falls little and memory does not grow as the file and the tables get larger. In the
database, a million results with their indexes take 208 MB, and their samples 60 MB.

| Way of writing, 20,000 records | Records per second |
|---|---|
| Single inserts | 308 |
| Batched inserts | 708 |
| COPY | 14,193 |

The triggers run once per statement, and only COPY writes a batch with one. Without them, the three
reached 1,558, 10,676 and 19,232.

| Batch size, 100,000 records | Records per second | Peak memory |
|---|---|---|
| 500 | 9,583 | 95 MB |
| 2,000 | 13,779 | 101 MB |
| 5,000 (default) | 14,876 | 113 MB |
| 20,000 | 15,944 | 174 MB |

A larger batch gains about 7%, but needs more memory and loses more work when it is interrupted. The
default therefore stays at 5,000.

For the million records, Python keeps a processor core busy for 26 of the 75 seconds, and PostgreSQL for 50. With
100,000 records, checking the four composite foreign keys costs about 2.8 of 6.7 seconds, and
[ADR 0008](adr/0008-copy-and-resumable-runs.md) explains why they stay.

How this was measured:

- Each time covers a complete ingestion: checksum, reading, validation, duplicate checks,
  storing and quarantine. The input includes damaged and repeated rows.
- Medians of three runs, each in a new process with empty tables. The variants took turns. All
  runs are in [ingestion_benchmark.json](../benchmarks/results/ingestion_benchmark.json), dated
  in UTC.
- Apple M3 Pro, PostgreSQL 18.7 with default settings in Docker with 4 CPUs and 6 GB, 5,000 rows
  per batch unless stated, one ingestion and no other load. This is a local measurement. A
  deployed database behind a network would give other numbers, especially for single inserts,
  which wait for an answer after every row.
- Every method committed the same batches. Single inserts would be slower still with a commit
  per row.
- Peak memory is that of the Python process, not of PostgreSQL.

`make benchmark-ingestion` repeats it in about 12 minutes.

## Not built yet

- Turnaround, waiting and run times are not stored. They are differences between times that
  every result already has, so queries will calculate them.
