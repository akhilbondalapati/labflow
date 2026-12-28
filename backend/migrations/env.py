"""Alembic entry point. `python -m app.migrate` passes in its own connection."""

import os

from alembic import context
from sqlalchemy import Connection, create_engine, text

from app.models import Base


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        # Two deployments starting together take turns instead of colliding. The number is
        # arbitrary. The lock ends with the transaction.
        connection.execute(text("SELECT pg_advisory_xact_lock(727001)"))
        context.run_migrations()


if (supplied := context.config.attributes.get("connection")) is not None:
    run(supplied)
else:
    # The alembic command line, used while developing: `alembic revision --autogenerate`.
    with create_engine(os.environ["LABFLOW_MIGRATION_DATABASE_URL"]).connect() as own:
        run(own)
