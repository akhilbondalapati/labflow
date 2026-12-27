"""Error envelope, request IDs and access logging."""

import json
from collections.abc import Iterator
from io import StringIO
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient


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
