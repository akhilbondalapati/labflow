# ADR 0011: Isolation Forest is evaluated, but not used

Status: accepted, 2026-12-29

## Context

The specification asks to evaluate Isolation Forest, and to introduce complex models only when they
improve measured performance. [ADR 0010](0010-statistical-detectors.md) left the comparison open.

## Decision

LabFlow keeps its statistical detectors. Isolation Forest and four classical methods stay in
`benchmarks/`, where the comparison can be repeated. scikit-learn is a development dependency and
is not part of the application image.

## Why

- **It is measurably worse.** On ten reserved datasets, the best of three forests has an F1 of 0.61,
  against 0.79. The 95% interval of the difference is 0.15 to 0.20.
- **It looks for rare hours, not for bad ones.** A binomial test also knows that 20 failures in 40
  tests are far more certain than 2 in 4. A forest has to be given that knowledge, and even then it
  is worse than the test it came from.
- **It explains nothing.** An alert would only say that an hour is unusual.

## How the comparison is kept fair

- All methods get the same evidence, the same condition on the size of the effect and the same rules
  for opening and closing an alert. This helps the others, because LabFlow's baselines were made for
  its own detectors.
- About ten versions of the forest were tried on development data, and the best is included. The
  first results were too poor to be true. The cause was a mistake in scaling its scores, which was
  corrected before the reserved data was generated.
- The rules, the methods and the scoring were committed before seeds 101 to 110 were generated.

## Consequences

- The target of 0.90 is not reached. [ANOMALY_DETECTION.md](../ANOMALY_DETECTION.md#why-not-090)
  explains why, and no threshold was changed afterwards.
- The reserved datasets are used up. A later version of the detectors needs new seeds.
