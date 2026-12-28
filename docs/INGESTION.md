# Ingestion

How source files become stored records, and what happens to rows that cannot be used. The code
is in [backend/app/ingestion](../backend/app/ingestion).

## Use it

```bash
make up
make data
make ingest
```

To ingest other files, run this from `backend/`:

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

Each file is one row in `ingestion_runs`, with its name, SHA-256 checksum, times, counts and
outcome. Rows, rejections and counts of a batch are committed in one transaction, and the
database itself checks that `received = accepted + rejected + duplicates`.

- **Memory does not grow with the file.** Only one batch is held at a time, and a single row
  may have at most 64 KiB. Tests check this for each format.
- **Damage stays local.** In the line-based formats a broken row cannot affect the next one.
  The price is that a quoted CSV value cannot contain a line break. No LabFlow field needs one.
- **A JSON array is less forgiving.** After broken syntax nothing shows where the next record
  starts, so the run fails there. Batches before that point stay stored.
- **Files are ingested once.** A file whose checksum belongs to a successful run is skipped,
  so a folder that receives a new file each day can be ingested repeatedly. `--again` forces
  a second pass, for example after the catalog was extended.
- **One ingestion runs at a time**, enforced by a PostgreSQL advisory lock.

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
first. Its laboratory, department and time are stored too when they can be read, so that
rejection rates can be followed by department. For a JSON array, the element's number takes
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

A test repeats this comparison in CI with smaller datasets in all three formats. The simulator
only produces faults it was designed to produce, so agreement shows that the rules are
implemented correctly, not that they cover everything a real laboratory might send. Other
cases, such as progress updates and unknown codes, have tests of their own.

## Not built yet

- Resuming an interrupted run at `last_line`. Until then, ingest the file again: the stored
  rows count as duplicates, but rows that were rejected are quarantined once more under the
  new run. A process that is killed leaves its run marked `running`.
- Faster loading with COPY, and measured throughput. Both are part of Session 5.
- Turnaround, waiting and run times are not stored. They are differences between times that
  every result already has, so queries will calculate them.
