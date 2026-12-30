# ADR 0006: One BRIN index for time ranges

Status: accepted, 2026-12-27

## Context

Four of the eight named queries read 30 days of results. The plan was a B-tree index for
each. Measurements on 1,031,367 results changed it:

- Without any index these queries take 27 to 29 ms, because PostgreSQL scans the table in
  parallel.
- Three B-trees matched to the queries take 81 MB, next to a 132 MB table, and bring them to
  between 1 and 5 ms.
- Two plain B-trees, one per time column, take 38 MB and were slower than BRIN on the three
  queries they were tried on, at 8 to 12 ms.
- One BRIN index on `(arrived_at, completed_at)` takes about 40 kB and brings them to
  between 6 and 9 ms.

## Decision

Use the BRIN index.

A B-tree has an entry for every row. A BRIN index stores only the earliest and latest time in
each group of 32 blocks, and PostgreSQL skips the groups that cannot match. This works
because results are inserted roughly in time order.

## Consequences

- All four queries are far below the 200 ms target, and inserts have almost no extra index
  to maintain.
- **It depends on insertion order.** Loading old data after new data would mix times within
  a block group and make the index less selective. Late records, about 1%, are harmless.
- PostgreSQL must read each matching group in full, so a query for one instrument uses more
  CPU than with a B-tree. If Session 10 shows that this limits concurrent requests, a B-tree
  on `(laboratory_id, department_id, completed_at)` is the first alternative.
  *Session 10 measured it: reading is not the limit ([ADR 0013](0013-daily-totals.md)).*
