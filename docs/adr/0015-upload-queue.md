# ADR 0015: Queue uploads in PostgreSQL and ingest them in a worker

Status: accepted, 2026-12-30

## Context

The interface uploads files. A large one takes over a minute to ingest, so the request cannot wait
for it, and the API should stay fast in the meantime.

## Decision

The API writes the file to a folder, adds a `pending` row to `ingestion_runs` and answers 202. A separate
process, `python -m app.worker`, takes the oldest pending run, ingests its file, and deletes the file.
Once nothing is waiting, it runs anomaly detection and the forecast once.

## Why

- **No second system.** The table of runs already had the states. Redis or RabbitMQ would be one more
  thing to run and back up, and could disagree with the database about what is done.
- **A process of its own**, because Python runs one thread at a time. Ingestion in a thread of the API
  would slow down every request, and a crash would take the API with it.
- **One code path.** The worker calls the same function as `make ingest`, so an interrupted upload continues
  after its last complete batch, and a repeated file is recognised by its checksum.
- **The file goes before the row.** It is in place before the row is committed, and deleted after the run
  is over. Whatever is interrupted, a file that is still there means that there is work left.

## What a request may do

The API has no authentication and is only reachable from the same computer. A page of another site that
is open in the same browser could still try to send something. The endpoint therefore only accepts
`application/octet-stream`. Browsers ask for permission before sending that type to another origin, and the
API never gives it. An ordinary upload form (`multipart/form-data`) would be sent without asking.

The name of an uploaded file is only stored and displayed. On disk, the file is named after its run.

## Consequences

- API and worker share a folder, a Docker volume. On several servers, this would have to become object storage.
- One file is ingested at a time, as before. More workers would not help.
- The worker asks for work every second. PostgreSQL could notify it, but one cheap query per second is
  simpler and also works after a lost connection.
- A file that ends the worker five times is given up, so that it cannot block the others.
- If the worker stops between ingestion and analysis, the analysis is missing until the next upload or
  `make detect` and `make forecast`.
