# ADR 0007: Records never extend the catalog

Status: accepted, 2026-12-27

## Context

Rows refer to laboratories, departments, instruments and tests by code. When a code is new,
ingestion could create it, or refuse the row.

## Decision

Laboratories, departments, instruments, tests and unit conversions come from
[catalog.toml](../../backend/app/ingestion/catalog.toml), which is loaded separately. A row
with an unknown code is rejected.

Reagent batches are the exception. They are registered when they first appear, and from then on
belong to that laboratory and department.

## Why

- If rows could add to the catalog, `LAB-01-CHE-1` would quietly become a new instrument. Its
  results would be missing from the real one, and both would look plausible.
- New instruments and tests are rare and planned, so a list of them is realistic. Reagent
  batches change every few weeks and nothing announces them.
- Units and conversion factors need a trusted source in any case.
- The file is written by hand and is independent of the simulator (ADR 0004). An error in one
  is therefore not repeated in the other.

## Consequences

- A new instrument's rows are rejected until it is listed. Nothing is lost: after the catalog
  is extended, ingesting the file again with `--again` accepts them.
- A mistyped reagent batch still creates a false batch.
- A test's unit and conversion factors, and an instrument's place, cannot be changed by loading
  the catalog, because stored results were interpreted with them. Correcting one needs a
  migration that also corrects the results.
- The catalog lists the three laboratories of the default dataset. The million-row dataset has
  eight, so the benchmark extends the catalog for its own database.
