# ADR 0002: Synchronous database access with psycopg 3

Status: accepted, 2026-12-27

## Decision

Use synchronous SQLAlchemy with psycopg 3. Endpoints that query the database are plain
`def` functions, which FastAPI runs in a thread pool.

## Why

- pandas, scikit-learn and statsmodels are synchronous. An async design would still have to
  push that work into threads.
- psycopg 3 supports `COPY` directly, which the ingestion pipeline needs.
- Async helps most with thousands of idle connections. Here, concurrency is limited by the
  connection pool and by PostgreSQL itself.

## Consequences

- Concurrent requests are capped by the thread pool (40 by default) and the connection pool
  (5, plus 5 overflow). Extra requests wait, for at most 5 seconds.
- A database call in an `async def` endpoint would block the whole server. Only `/health`
  is async, and it does no I/O.
- Session 10 will measure latency under concurrent load. If threads turn out to be the
  bottleneck, this decision should be revisited.
