# ADR 0004: The simulator is a separate project with a separate answer key

Status: accepted, 2026-12-27

## Context

The specification requires that injected anomaly labels never reach model features. The
generator knows every label, so it is the most likely source of a leak.

## Decision

- `simulation/` has its own `pyproject.toml` and environment. The backend cannot import it,
  and the API image does not contain it.
- Records and labels go to different folders, `source/` and `ground_truth/`. Ingestion will
  be pointed only at `source/`. The manifest lists the requested anomalies, so it counts as
  part of the answer key.
- Waiting times come from a first-come, first-served queue with limited capacity, not from a
  distribution.

## Why

- A rule that the project structure enforces is stronger than one people must remember.
- With a real queue, a slowdown or outage causes waiting as a side effect, as it would in a
  laboratory. Drawing waiting times directly would write each anomaly straight into the
  column that a detector reads.

## Consequences

- Test names, units and valid conversions will be defined in both projects. This is
  deliberate: ingestion must work from its own rules, not the generator's.
- There are two Python environments to install and check.
