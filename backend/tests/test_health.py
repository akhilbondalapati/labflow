import socket
import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.main import create_app
from tests.conftest import make_settings


def test_health_is_ok_while_the_database_is_down(offline_client: TestClient) -> None:
    response = offline_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


def test_ready_returns_503_without_leaking_connection_details(
    offline_client: TestClient, log_output: StringIO
) -> None:
    response = offline_client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "database": {"status": "unavailable", "latency_ms": None},
    }
    logged = log_output.getvalue()
    assert "database unavailable" in logged
    assert "s3cret-pw" not in logged


def test_ready_gives_up_on_a_database_that_never_answers() -> None:
    """A server that accepts the connection and then hangs must not hang the probe."""
    with socket.create_server(("127.0.0.1", 0)) as silent_server:
        port = silent_server.getsockname()[1]
        url = f"postgresql+psycopg://labflow:labflow@127.0.0.1:{port}/labflow_test"
        with TestClient(create_app(make_settings(url, db_connect_timeout_s=2))) as client:
            started = time.perf_counter()
            assert client.get("/ready").status_code == 503
            assert time.perf_counter() - started < 5


@pytest.mark.integration
def test_ready_reports_a_measured_latency(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["database"]["status"] == "ok"
    assert body["database"]["latency_ms"] > 0


@pytest.mark.integration
def test_more_concurrent_requests_than_connections_all_succeed(database_url: str) -> None:
    settings = make_settings(database_url, db_pool_size=2, db_max_overflow=0)
    with TestClient(create_app(settings)) as client, ThreadPoolExecutor(20) as pool:
        statuses = list(pool.map(lambda _: client.get("/ready").status_code, range(60)))
    assert statuses == [200] * 60
