"""Receives files for ingestion. The worker ingests them, so that a large file cannot slow down the
API (docs/adr/0015-upload-queue.md)."""

import hashlib
import shutil
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, select
from starlette.requests import ClientDisconnect

from app.api.records import job_fields
from app.core.config import Settings
from app.core.errors import InvalidQueryError
from app.ingestion.jobs import RECEIVING, submit
from app.ingestion.pipeline import Source
from app.ingestion.sources import SourceError, detect_format
from app.models import IngestionRun
from app.schemas.errors import ErrorResponse
from app.schemas.records import IngestionJob

router = APIRouter(prefix="/ingestion/jobs", tags=["ingestion"])

CONTENT_TYPE = "application/octet-stream"
# PostgreSQL usually shares the disk, and stops when it is full.
RESERVED_BYTES = 1_000_000_000


class UploadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=1,
        max_length=255,
        pattern=r"^[^\x00-\x1f\x7f/\\]+$",
        description="Name of the file. Its ending says how to read it: .csv, .jsonl or .json",
        examples=["records-2026-07-01.csv"],
    )


@dataclass(frozen=True)
class Received:
    source: Source
    digest: str


async def _receive(
    request: Request, query: Annotated[UploadQuery, Query()]
) -> AsyncIterator[Received]:
    """Write the body to a temporary file, piece by piece, and remove whatever is left of it."""
    # A page of another site can make a browser send a form or plain text to this API, but not
    # this type. The browser asks for permission first, and the API never gives it.
    if request.headers.get("content-type") != CONTENT_TYPE:
        raise HTTPException(415, f"Send the file as {CONTENT_TYPE}.")
    settings: Settings = request.app.state.settings
    limit = settings.max_upload_mb * 1_000_000
    too_large = HTTPException(413, f"A file may have at most {settings.max_upload_mb} MB.")
    announced = int(request.headers.get("content-length", limit))
    if announced > limit:
        raise too_large
    try:
        source_format = detect_format(Path(query.name))
    except SourceError as error:
        raise InvalidQueryError("name", str(error)) from None

    folder = settings.upload_dir
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < announced + RESERVED_BYTES:
        raise HTTPException(507, "There is not enough free disk space for this file.")
    digest, size = hashlib.sha256(), 0
    with tempfile.NamedTemporaryFile(prefix=RECEIVING, dir=folder, delete=False) as file:
        path = Path(file.name)
        try:
            async for piece in request.stream():
                size += len(piece)
                if size > limit:
                    raise too_large
                digest.update(piece)
                await to_thread.run_sync(file.write, piece)
            file.close()
            if size == 0:
                raise HTTPException(400, "The file is empty.")
            yield Received(Source(path, query.name, source_format), digest.hexdigest())
        except ClientDisconnect:
            raise HTTPException(400, "The upload was cut off.") from None
        finally:
            path.unlink(missing_ok=True)  # noqa: ASYNC240 - takes no time worth a thread


@router.post(
    "",
    status_code=202,
    responses={
        200: {"model": IngestionJob, "description": "Known already, so nothing will change"},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        507: {"model": ErrorResponse},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {CONTENT_TYPE: {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
def create_job(
    request: Request, response: Response, received: Annotated[Received, Depends(_receive)]
) -> IngestionJob:
    """Upload a file. The body is the file itself. The answer comes before the file is ingested, so
    ask for the job again to follow it."""
    settings: Settings = request.app.state.settings
    engine: Engine = request.app.state.engine
    source = received.source
    # Not before the file has arrived, or slow uploads would use up the connections.
    with engine.begin() as connection:
        job_id, queued = submit(
            connection, settings.upload_dir, source.path, source, received.digest
        )
        row: Any = connection.execute(
            select(IngestionRun.__table__).where(IngestionRun.id == job_id)
        ).one()
    response.status_code = 202 if queued else 200
    response.headers["Location"] = f"{router.prefix}/{job_id}"
    return IngestionJob(**job_fields(row))
