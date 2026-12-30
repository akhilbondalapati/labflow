# ADR 0008: Load with COPY, and continue interrupted runs

Status: accepted, 2026-12-27

## Context

Session 4 wrote batches with ordinary inserts, which took most of the time. An interrupted run
could not be continued, and a killed process left it marked `running` forever.

## Decision

New rows are written with `COPY` directly into their tables. Updates are copied into a temporary
staging table and applied with one statement. All constraints stay in place while loading.

Ingesting an unfinished file again continues its run after the last committed line. Every
ingestion first closes runs that are still marked `running`.

## Why

**COPY.** Complete ingestions of the same file, including reading and validation, were compared:

| Way of writing | Records per second |
|---|---|
| Single inserts | 1,558 |
| Batched inserts | 10,676 |
| COPY | 19,232 |

*These are the numbers of that day. The triggers of [ADR 0013](0013-daily-totals.md) made every way
slower, and single inserts most of all. [INGESTION.md](../INGESTION.md#speed) has the current ones.*

**No staging table for new rows.** Passing everything through staging, with `INSERT ... ON
CONFLICT DO UPDATE`, was tried on 100,000 rows. It took 5.5 and 5.8 s, against 5.1 and 4.9 s
for direct `COPY`. It would also hide mistakes: a conflict that Python failed to resolve would
overwrite a stored result, where a plain `COPY` stops at the unique constraint.

**A staging table for updates.** In a trial where nearly every row was an update, it took 2.8 s
for 50,000 rows, against 4.5 s for one `UPDATE` per row. These two trials were made
while designing, with one or two runs each, and are not part of the repeatable benchmark.

**Foreign keys stay.** Without the four composite foreign keys of `test_results`, loading
100,000 rows takes 3.0 s instead of about 5.1 s. That is the price of having the database refuse
contradictory rows (ADR 0005). Loading is far above its target, so correctness is worth more.

**A position inside the transaction.** The last line is committed with the rows before it. No
separate checkpoint can therefore disagree with the data.

**Closing abandoned runs without a timeout.** PostgreSQL releases an advisory lock when its
session ends. Whoever holds the ingestion lock knows that no other ingestion exists, so no guess
about how long is too long is needed.

## Consequences

- `COPY` runs on the psycopg connection below SQLAlchemy. Its errors are psycopg's own, and a
  lost connection has to be reported to SQLAlchemy by hand.
- After a lost connection, the process does not try to mark its run as failed. A new connection
  would not hold the lock, and another process might already have continued the run.
- Rows before the interruption were judged by the catalog of that time. If the catalog changed
  in between, `--again` processes the whole file with the new one.
- An interrupted `--again` is not continued. Repeating it starts over.
- Continuing reads the file from its start and passes over the lines already done. That is simple
  and costs little next to loading.
