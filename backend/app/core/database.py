"""PostgreSQL engine construction."""

from sqlalchemy import Engine, create_engine

from app.core.config import Settings


def build_engine(settings: Settings) -> Engine:
    """Create a pooled engine. No connection is opened until the first query.

    Every wait is bounded (pool checkout, connect, statement), so a slow or unreachable
    database produces an error instead of exhausting the API's worker threads.
    """
    options = {
        "statement_timeout": settings.db_statement_timeout_ms,
        "timezone": "UTC",
        # Starting parallel workers takes longer than reading a month. With a higher price than
        # the default of 1,000, PostgreSQL uses them only for long periods. Under load, this
        # allows about 14% more requests (docs/PERFORMANCE.md).
        "parallel_setup_cost": 10_000,
    }
    return create_engine(
        str(settings.database_url),
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_s,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": settings.db_connect_timeout_s,
            "application_name": "labflow-api",
            "options": " ".join(f"-c {name}={value}" for name, value in options.items()),
        },
    )
