"""Error envelope, request IDs and access logging."""

import json
from collections.abc import Iterator
from io import StringIO
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.conftest import UNREACHABLE_URL, make_settings

DEFAULT_HOSTS = Settings.model_fields["allowed_hosts"].default


@pytest.fixture
def app(offline_app: FastAPI) -> FastAPI:
    @offline_app.get("/_test/crash")
    def crash() -> None:
        raise RuntimeError("internal detail")

    @offline_app.get("/_test/items/{item_id}")
    def item(item_id: int, limit: int) -> dict[str, int]:
        return {"item_id": item_id, "limit": limit}

    @offline_app.get("/_test/broken-stream")
    def broken_stream() -> StreamingResponse:
        def chunks() -> Iterator[bytes]:
            yield b"partial"
            raise RuntimeError("stream failed")

        return StreamingResponse(chunks())

    return offline_app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


def logs_for(app: FastAPI, log_output: StringIO, path: str, **headers: str) -> list[dict[str, Any]]:
    """Make one request and return what the request logger wrote.

    The access line is written after the response is sent. Closing the client waits for the
    application to finish, so the output is only read once the line must be there.
    """
    log_output.seek(0)
    log_output.truncate()
    with TestClient(app) as client:
        client.get(path, headers=headers)
    entries = [json.loads(line) for line in log_output.getvalue().splitlines()]
    return [entry for entry in entries if entry["logger"] == "labflow.request"]


def test_unknown_path_uses_the_error_envelope(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.json()["error"] == {
        "code": "not_found",
        "message": "Not Found",
        "details": [],
        "request_id": response.headers["X-Request-ID"],
    }


def test_wrong_method_keeps_the_allow_header(client: TestClient) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert response.headers["Allow"] == "GET"


def test_validation_errors_name_every_invalid_field(client: TestClient) -> None:
    response = client.get("/_test/items/not-a-number")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert {detail["field"] for detail in error["details"]} == {"path.item_id", "query.limit"}


def test_crash_returns_500_without_leaking_the_cause(client: TestClient) -> None:
    response = client.get("/_test/crash", headers={"X-Request-ID": "trace-1"})
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-1"
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["request_id"] == "trace-1"
    assert "internal detail" not in response.text


def test_crash_is_logged_with_its_cause(app: FastAPI, log_output: StringIO) -> None:
    crash, access = logs_for(app, log_output, "/_test/crash", **{"X-Request-ID": "trace-1"})
    assert "internal detail" in crash["exception"]
    assert crash["request_id"] == access["request_id"] == "trace-1"
    assert access["status"] == 500


def test_error_after_the_response_started_is_not_swallowed(client: TestClient) -> None:
    with pytest.raises(RuntimeError, match="stream failed"):
        client.get("/_test/broken-stream")


@pytest.mark.parametrize("supplied", ["a" * 65, "has space", 'quote"', ""])
def test_unsafe_request_ids_are_replaced(client: TestClient, supplied: str) -> None:
    returned = client.get("/health", headers={"X-Request-ID": supplied}).headers["X-Request-ID"]
    assert returned != supplied
    assert len(returned) == 32


def test_access_log_records_the_route_template(app: FastAPI, log_output: StringIO) -> None:
    (entry,) = logs_for(app, log_output, "/_test/items/7?limit=3")
    assert entry["path"] == "/_test/items/7"
    assert entry["route"] == "/_test/items/{item_id}"
    assert entry["method"] == "GET"
    assert entry["status"] == 200
    assert entry["duration_ms"] >= 0


def test_only_failing_probes_are_logged(app: FastAPI, log_output: StringIO) -> None:
    assert logs_for(app, log_output, "/health") == []
    (entry,) = logs_for(app, log_output, "/ready")
    assert entry["status"] == 503


def test_openapi_documents_the_error_envelope(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    responses = schema["paths"]["/health"]["get"]["responses"]
    assert responses["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert "HTTPValidationError" not in schema["components"]["schemas"]


@pytest.mark.parametrize(
    "host", ["localhost", "LOCALHOST:8001", "127.0.0.1:8001", "127.0.0.1:", "[::1]", "[::1]:8001"]
)
def test_this_computer_may_ask_under_all_its_names(host: str) -> None:
    app = create_app(make_settings(UNREACHABLE_URL, allowed_hosts=DEFAULT_HOSTS))
    with TestClient(app) as client:
        assert client.get("/health", headers={"Host": host}).status_code == 200


OTHER_HOSTS = ["evil.example", "evil.example:8001", "localhost.evil.example", "evil-localhost", "",
               "127.0.0.1.evil.example", "localhost:8001@evil.example", "localhost:x", "[::1",
               "10.0.0.7"]  # fmt: skip
ANYTHING = [("GET", "/health"), ("GET", "/api/v1/samples"), ("GET", "/openapi.json"),
            ("POST", "/api/v1/ingestion/jobs?name=a.csv"), ("GET", "/nope")]  # fmt: skip


@pytest.mark.parametrize("host", OTHER_HOSTS)
def test_requests_for_other_hosts_are_refused_before_anything_happens(
    host: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """DNS rebinding: a name of somebody else's that points to this computer."""
    app = create_app(make_settings(UNREACHABLE_URL, allowed_hosts=DEFAULT_HOSTS))
    with TestClient(app) as client:
        for method, path in ANYTHING:
            response = client.request(method, path, headers={"Host": host})
            # The database is not reachable, so 421 also shows that it was not asked.
            assert response.status_code == 421
            assert response.json()["error"]["code"] == "misdirected_request"
            assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [entry["status"] for entry in logged if "status" in entry] == [421] * len(ANYTHING)


def test_no_other_site_gets_permission(client: TestClient) -> None:
    """Without these headers, browsers keep answers from other sites, and do not send uploads."""
    origin = {"Origin": "https://evil.example"}
    asked = {**origin, "Access-Control-Request-Method": "POST"}
    asked["Access-Control-Request-Headers"] = "content-type"
    for response in (
        client.get("/health", headers=origin),
        client.options("/api/v1/ingestion/jobs", headers=asked),
    ):
        assert not [name for name in response.headers if name.startswith("access-control")]
    assert client.options("/api/v1/ingestion/jobs", headers=asked).status_code == 405


@pytest.mark.parametrize(("environment", "status"), [("development", 200), ("production", 404)])
def test_pages_with_scripts_from_elsewhere_are_only_for_development(
    environment: str, status: int
) -> None:
    with TestClient(create_app(make_settings(UNREACHABLE_URL, environment=environment))) as client:
        assert [client.get(path).status_code for path in ("/docs", "/redoc")] == [status] * 2
        assert client.get("/openapi.json").status_code == 200
