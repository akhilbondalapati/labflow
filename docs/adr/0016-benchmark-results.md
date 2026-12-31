# ADR 0016: Keep benchmark results as files, and response times in memory

Status: accepted, 2026-12-31

## Context

The performance page shows results of benchmarks, and what the running system does. Both need a source
that cannot be confused with an estimate.

## Decision

- **Benchmarks write JSON files into the repository.** The API reads them from its image and sends them with
  their date, computer, versions, settings and commit. The charts in the documentation are drawn from the same files
  by the same reader.
- **The API remembers how long the last 1,000 requests to each endpoint took**, in the memory of its process.

## Why

- **A result belongs to a version of the code.** As a file, it is reviewed, dated and kept in the history like
  the code it describes. In the database, it would disappear with it, or stay after the code had changed.
- **A visitor cannot start a benchmark.** It takes minutes, uses the whole computer and needs the database's owner.
- **One reader** means that the page and the documentation cannot show different numbers. A test compares
  a fingerprint in every chart with the results, so an old chart fails the build.
- **No Prometheus and Grafana.** They are the usual answer for several servers and long periods. For one process,
  a short list per endpoint answers the question "is it fast now?" and has nothing to operate.

## Consequences

- New results appear after the image is built again, which `make up` does.
- The image is built from two folders. `docker compose` knows both. Plain `docker build` needs
  `--build-context results=benchmarks/results`.
- Response times are gone after a restart, and the page says since when they were measured. With several API
  processes, each would know only its own requests.
- A file that cannot be read is logged and shown as "not measured". It does not hide the other results.
