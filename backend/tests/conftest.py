import logging
import os
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.main import create_app
from app.migrate import MigrationSettings, migrate
from app.models import Base

DEFAULT_TEST_URL = "postgresql+psycopg://labflow:labflow@127.0.0.1:5433/labflow_test"
# Port 1 is never listening, so this gives a genuine connection failure without a mock.
UNREACHABLE_URL = "postgresql+psycopg://labflow:s3cret-pw@127.0.0.1:1/labflow_test"

SIMULATION = Path(__file__).parents[2] / "simulation"


def make_settings(database_url: str, **overrides: object) -> Settings:
    return Settings.model_validate(
        {
            "environment": "test",
            "database_url": database_url,
            "allowed_hosts": "testserver",  # what the test client calls itself
            **overrides,
        }
    )


@pytest.fixture
def offline_app() -> FastAPI:
    """An application whose database cannot be reached."""
    return create_app(make_settings(UNREACHABLE_URL))


@pytest.fixture
def log_output(offline_app: FastAPI) -> Iterator[StringIO]:
    """Everything logged during a test, as formatted JSON lines.

    This uses its own handler because the application's one keeps the stdout that existed
    when the app was created, which is not the stream capsys reads in the test body.
    """
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logging.getLogger().addHandler(handler)
    yield stream
    logging.getLogger().removeHandler(handler)


@pytest.fixture
def offline_client(offline_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(offline_app) as client:
        yield client


def recreate_database(url: URL) -> None:
    """Replace a test database with an empty one."""
    name = url.database or ""
    if not name.endswith("_test") or not name.replace("_", "").isalnum():
        pytest.exit(f"refusing to replace {name!r}: the name must end in _test")
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def database_url() -> str:
    """URL of an empty database that exists only for the tests.

    A missing server is an error rather than a skip, so integration tests can never pass
    by not running. Use `-m "not integration"` to leave them out deliberately.
    """
    url = make_url(os.environ.get("LABFLOW_TEST_DATABASE_URL", DEFAULT_TEST_URL))
    recreate_database(url)
    return url.render_as_string(hide_password=False)


@pytest.fixture
def client(database_url: str) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(database_url))) as client:
        yield client


@dataclass(frozen=True)
class IngestionDatabase:
    """A migrated database of its own, because the pipeline commits what it stores."""

    owner_url: str
    api_url: str  # the restricted role, which cannot delete

    def clear(self) -> None:
        tables = ", ".join(Base.metadata.tables)
        engine = create_engine(self.owner_url)
        with engine.begin() as connection:
            connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))
        engine.dispose()


@pytest.fixture(scope="session")
def ingestion_db(database_url: str) -> Iterator[IngestionDatabase]:
    owner = make_url(database_url).set(database="labflow_ingestion_test")
    api = owner.set(username="labflow_ingestion_test", password="only-for-tests")  # noqa: S106
    recreate_database(owner)
    urls = [url.render_as_string(hide_password=False) for url in (owner, api)]
    migrate(MigrationSettings.model_validate(
        {"migration_database_url": urls[0], "database_url": urls[1]}))  # fmt: skip
    yield IngestionDatabase(*urls)
    # Roles belong to the server rather than a database, so this one would outlive the tests.
    engine = create_engine(owner)
    with engine.begin() as connection:
        connection.execute(text("DROP OWNED BY labflow_ingestion_test"))
        connection.execute(text("DROP ROLE labflow_ingestion_test"))
    engine.dispose()


def simulate(out: Path, *options: str) -> Path:
    """Run the simulator as a separate program, because the backend cannot import it."""
    command = ["uv", "run", "--locked", "python", "-m", "labsim", "--out", str(out), *options]
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    subprocess.run(command, cwd=SIMULATION, env=environment, check=True, capture_output=True)  # noqa: S603
    return out
