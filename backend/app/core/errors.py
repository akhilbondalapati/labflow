"""Consistent error responses."""

import logging
from collections.abc import Mapping
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg.errors import QueryCanceled
from sqlalchemy.exc import OperationalError, TimeoutError
from starlette.exceptions import HTTPException

from app.core.logging import request_id_var
from app.schemas.errors import ErrorBody, ErrorDetail, ErrorResponse

logger = logging.getLogger("labflow.errors")


class InvalidQueryError(Exception):
    """A query parameter that has the right form but asks for something impossible."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.detail = ErrorDetail(field=f"query.{field}", message=message, type="invalid_value")


def error_response(
    status: int,
    code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=code, message=message, details=details or [], request_id=request_id_var.get()
        )
    )
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


async def _handle_http_exception(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)  # noqa: S101 - narrows the type for mypy
    code = HTTPStatus(exc.status_code).name.lower()
    return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)


async def _handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101 - narrows the type for mypy
    # The rejected input is left out on purpose: it can be large, and it may be sensitive.
    details = [
        ErrorDetail(
            field=".".join(str(part) for part in error["loc"]),
            message=error["msg"],
            type=error["type"],
        )
        for error in exc.errors()
    ]
    return error_response(422, "validation_error", "The request is invalid.", details)


async def _handle_invalid_query(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, InvalidQueryError)  # noqa: S101 - narrows the type for mypy
    return error_response(422, "validation_error", "The request is invalid.", [exc.detail])


async def _handle_database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    """Too slow, too busy or gone. Trying again may help, unlike after a 500."""
    cause = getattr(exc, "orig", None) or exc
    # Only its type: the message can contain host names and query parameters.
    logger.warning("database unavailable", extra={"fields": {"error": type(cause).__name__}})
    if isinstance(cause, QueryCanceled):
        message = "The query took too long. Try a shorter period."
        return error_response(503, "query_timeout", message)
    return error_response(503, "database_unavailable", "The database is not available.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(InvalidQueryError, _handle_invalid_query)
    app.add_exception_handler(OperationalError, _handle_database_unavailable)
    app.add_exception_handler(TimeoutError, _handle_database_unavailable)
    app.add_exception_handler(HTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
