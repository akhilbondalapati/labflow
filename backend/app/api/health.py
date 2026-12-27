"""Liveness and readiness probes.

/health says the process is running and never touches the database. /ready says it can
serve traffic. If liveness depended on the database, an orchestrator would restart healthy
API containers during a database outage, which helps nobody.
"""

import logging
import time

from fastapi import APIRouter, Request, Response
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app import __version__
from app.core.config import Settings
from app.schemas.health import DatabaseCheck, HealthResponse, ReadinessResponse

logger = logging.getLogger("labflow.health")
router = APIRouter(tags=["health"])


@router.get("/health")
async def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    return HealthResponse(version=__version__, environment=settings.environment)


@router.get("/ready", responses={503: {"model": ReadinessResponse}})
def ready(request: Request, response: Response) -> ReadinessResponse:
    engine: Engine = request.app.state.engine
    started = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        # The reason goes to the log only, since driver errors name hosts and users.
        logger.warning("database unavailable", extra={"fields": {"reason": str(exc)}})
        response.status_code = 503
        return ReadinessResponse(status="not_ready", database=DatabaseCheck(status="unavailable"))
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    return ReadinessResponse(
        status="ready", database=DatabaseCheck(status="ok", latency_ms=latency_ms)
    )
