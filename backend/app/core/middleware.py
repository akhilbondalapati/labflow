"""Request correlation, access logging, the last-resort error response and the host check."""

import logging
import re
import time
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response
from app.core.logging import request_id_var
from app.core.response_times import RecentRequests

logger = logging.getLogger("labflow.request")

API_PREFIX = "/api/v1"
REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PORT = re.compile(r":\d*$")
_PROBE_PATHS = frozenset({"/health", "/ready"})


class AllowedHostsMiddleware:
    """Refuse requests that were meant for another host.

    The owner of a domain can let its name point to 127.0.0.1. A page of that domain, open in a
    browser on this computer, could then read and send anything here, and the browser would take it
    for a conversation within one site. Only the Host header shows the difference.
    """

    def __init__(self, app: ASGIApp, allowed: frozenset[str]) -> None:
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        host = _PORT.sub("", Headers(scope=scope).get("host", "").lower())
        if host in self.allowed:
            await self.app(scope, receive, send)
            return
        message = "This host name is not allowed. LABFLOW_ALLOWED_HOSTS lists those that are."
        await error_response(421, "misdirected_request", message)(scope, receive, send)


class RequestContextMiddleware:
    """Assign a request ID, log and time each request once, and turn crashes into a 500 envelope.

    This is plain ASGI rather than BaseHTTPMiddleware so that streamed responses are not
    buffered. Crashes are handled here rather than in a FastAPI exception handler because
    Starlette runs the catch-all handler outside user middleware, which would lose the ID.
    """

    def __init__(self, app: ASGIApp, recent: RecentRequests) -> None:
        self.app = app
        self.recent = recent

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # A caller's ID is reused only if it is short and plain, since it is echoed back.
        supplied = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        request_id = supplied if _VALID_REQUEST_ID.fullmatch(supplied) else uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status: int | None = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            logger.exception("unhandled error")
            if status is not None:
                raise  # Headers are already sent, so the server must abort the response.
            response = error_response(500, "internal_error", "An unexpected error occurred.")
            await response(scope, receive, send_with_id)
        finally:
            ms = (time.perf_counter() - started) * 1000
            route = getattr(scope.get("route"), "path", None)
            if route is not None and scope["path"].startswith(f"{API_PREFIX}/"):
                endpoint = route.removeprefix(API_PREFIX)
                failed = status is None or status >= 500
                self.recent.add(scope["method"], endpoint, ms, failed)
            is_quiet = scope["path"] in _PROBE_PATHS and status is not None and status < 400
            logger.log(
                logging.DEBUG if is_quiet else logging.INFO,
                "request",
                extra={
                    "fields": {
                        "method": scope["method"],
                        "path": scope["path"],
                        "route": route,
                        "status": status,
                        "duration_ms": round(ms, 2),
                    }
                },
            )
            request_id_var.reset(token)
