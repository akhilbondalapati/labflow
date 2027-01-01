"""Application factory. Run with: uvicorn --factory app.main:create_app"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from app import __version__
from app.api import analytics, anomalies, forecasts, health, performance, records, uploads
from app.core.config import Settings
from app.core.database import build_engine
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import API_PREFIX, AllowedHostsMiddleware, RequestContextMiddleware
from app.core.response_times import RecentRequests
from app.schemas.errors import ErrorResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()  # filled from the environment
    configure_logging(settings.log_level)
    engine = build_engine(settings)
    production = settings.environment == "production"

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(
        title="LabFlow API",
        version=__version__,
        description="Operational analytics over synthetic laboratory data.",
        lifespan=lifespan,
        # These pages load scripts from another server, which is fine only while developing.
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        responses={422: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.recent_requests = RecentRequests()
    # The one that is added last runs first, so refused hosts are logged as well.
    app.add_middleware(AllowedHostsMiddleware, allowed=settings.allowed_hosts)
    app.add_middleware(RequestContextMiddleware, recent=app.state.recent_requests)
    register_error_handlers(app)
    app.include_router(health.router)
    unavailable: dict[int | str, dict[str, Any]] = {503: {"model": ErrorResponse}}
    routers = (
        analytics.router, anomalies.router, forecasts.router, records.router, uploads.router,
        performance.router,
    )  # fmt: skip
    for router in routers:
        app.include_router(router, prefix=API_PREFIX, responses=unavailable)
    return app
