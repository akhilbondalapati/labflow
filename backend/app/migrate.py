"""Bring a database up to date: python -m app.migrate

Two PostgreSQL roles are involved. The owner creates and changes tables. The API's own role
can only read and write rows, so a flaw in the API cannot change the schema or erase history.
"""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Connection, create_engine, make_url

from app.core.config import DatabaseUrl
from app.core.logging import configure_logging

logger = logging.getLogger("labflow.migrate")

MIGRATIONS = Path(__file__).parents[1] / "migrations"


class MigrationSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LABFLOW_", extra="ignore", hide_input_in_errors=True
    )

    migration_database_url: DatabaseUrl = Field(repr=False)  # the owner
    database_url: DatabaseUrl = Field(repr=False)  # the role the API uses


def alembic_config(connection: Connection) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.attributes["connection"] = connection
    return config


def grant_api_role(connection: Connection, user: str, password: str) -> None:
    """Create or update the API's role with only the rights it needs. Safe to repeat."""
    # psycopg is used directly because role names and passwords cannot be bound parameters.
    driver = connection.connection.driver_connection
    if driver is None:
        raise RuntimeError("the connection is closed")
    role = sql.Identifier(user)
    # Hashed here, so that the plain password never appears in the server's statement log.
    hashed = driver.pgconn.encrypt_password(password.encode(), user.encode(), b"scram-sha-256")
    with driver.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [user])
        if cursor.fetchone() is None:
            cursor.execute(sql.SQL("CREATE ROLE {}").format(role))
        for statement in (
            "ALTER ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {password}",
            "GRANT USAGE ON SCHEMA public TO {role}",
            # No DELETE or TRUNCATE: nothing the API does should make records disappear.
            "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO {role}",
            "REVOKE INSERT, UPDATE ON alembic_version FROM {role}",
            # Only the triggers on test_results write to the totals.
            "REVOKE INSERT, UPDATE ON daily_tests, instrument_days FROM {role}",
        ):
            cursor.execute(
                sql.SQL(statement).format(role=role, password=sql.Literal(hashed.decode()))
            )


def migrate(settings: MigrationSettings) -> None:
    owner = make_url(str(settings.migration_database_url))
    api = make_url(str(settings.database_url))
    if not api.username or not api.password:
        raise ValueError("LABFLOW_DATABASE_URL needs a user and a password")
    if api.username == owner.username:
        raise ValueError("the API must not use the role that owns the schema")

    engine = create_engine(owner)
    try:
        # One transaction: either the schema and its permissions both change, or neither does.
        with engine.begin() as connection:
            command.upgrade(alembic_config(connection), "head")
            grant_api_role(connection, api.username, api.password)
    finally:
        engine.dispose()
    logger.info("database is up to date", extra={"fields": {"api_role": api.username}})


if __name__ == "__main__":
    configure_logging("INFO")
    migrate(MigrationSettings())
