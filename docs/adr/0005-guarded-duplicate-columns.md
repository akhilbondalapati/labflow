# ADR 0005: Repeat key columns on results, guarded by composite foreign keys

Status: accepted, 2026-12-27

## Context

Almost every analytical query filters results by laboratory or department, or measures the
time since arrival. In a fully normalized schema these facts belong to the sample and the
test definition, so each query would need joins. Copying them normally risks copies that
disagree.

## Decision

`test_results` repeats `laboratory_id`, `department_id` and `arrived_at`. Composite foreign
keys tie each copy to its origin. For example, `(sample_id, laboratory_id, arrived_at)` must
match one row of `samples`.

## Why

- PostgreSQL refuses a row in which a copy is wrong, so the copies cannot drift apart.
- The same keys enforce a rule that ordinary ones cannot: a result's instrument and reagent
  batch must belong to its laboratory and department.
- The turnaround query takes 9.0 ms, against 15.1 ms with a join to `samples`. That is a
  useful gain, but not a dramatic one. The integrity rule matters at least as much.

## Consequences

- Each result is about 12 bytes wider, and each parent table needs one extra unique key.
- Every insert checks four composite keys. Session 5 will measure what this costs.
- Correcting a sample's arrival time is refused while it has results. Both must change
  together, which would need a deferred or cascading key.
