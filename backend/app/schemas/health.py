from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    environment: str


class DatabaseCheck(BaseModel):
    status: Literal["ok", "unavailable"]
    latency_ms: float | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    database: DatabaseCheck
