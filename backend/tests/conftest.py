import logging
import os
from collections.abc import Iterator
from io import StringIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.main import create_app

DEFAULT_TEST_URL = "postgresql+psycopg://labflow:labflow@127.0.0.1:5433/labflow_test"
# Port 1 is never listening, so this gives a genuine connection failure without a mock.
UNREACHABLE_URL = "postgresql+psycopg://labflow:s3cret-pw@127.0.0.1:1/labflow_test"


def make_settings(database_url: str, **overrides: object) -> Settings:
    return Settings.model_validate(
        {"environment": "test", "database_url": database_url, **overrides}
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
