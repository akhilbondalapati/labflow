from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from app.core.database import build_engine
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


@pytest.fixture
def engine(database_url: str) -> Iterator[Engine]:
    engine = build_engine(make_settings(database_url, db_statement_timeout_ms=200))
    yield engine
    engine.dispose()


def test_sessions_use_utc(engine: Engine) -> None:
    with engine.connect() as connection:
        assert connection.scalar(text("SHOW timezone")) == "UTC"


def test_slow_statements_are_cancelled(engine: Engine) -> None:
    with engine.connect() as connection, pytest.raises(OperationalError, match="statement timeout"):
        connection.execute(text("SELECT pg_sleep(5)"))


def test_pool_replaces_connections_the_server_closed(engine: Engine) -> None:
    """pool_pre_ping must hide a dropped connection, such as after a database restart."""
    with engine.connect() as connection:
        first_pid = connection.scalar(text("SELECT pg_backend_pid()"))

    # A second engine does the killing, because the first one would reuse its connection.
    killer = build_engine(make_settings(engine.url.render_as_string(hide_password=False)))
    with killer.connect() as connection:
        connection.execute(text("SELECT pg_terminate_backend(:pid, 2000)"), {"pid": first_pid})
    killer.dispose()

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT pg_backend_pid()")) != first_pid
