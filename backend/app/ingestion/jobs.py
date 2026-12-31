"""Uploaded files on their way from the API, which receives them, to the worker, which ingests them.

The table of runs is the queue, so there is no second place that could disagree with it. A file is
stored under the number of its run and deleted when the run is over. A file that is still there
therefore means that there is work left, whatever interrupted it.
"""

from pathlib import Path
from typing import Any

from sqlalchemy import Connection, Engine, Row, func, insert, or_, select, update

from app.ingestion.pipeline import RUNS, Source, close_abandoned_runs
from app.ingestion.sources import SourceFormat
from app.models import RunStatus

UPLOAD_LOCK = 727_005  # migrations use 727001, ingestion 727002, analysis 727003 and 727004
# A file that brings the worker down must not do so forever.
MAX_ATTEMPTS = 5
RECEIVING = "receiving-"  # start of the name of a file that is not complete yet
MISSING = "the uploaded file is no longer there"


def path_of(folder: Path, run_id: int, source_format: str) -> Path:
    return folder / f"{run_id}.{source_format}"


def submit(
    connection: Connection, folder: Path, received: Path, source: Source, digest: str
) -> tuple[int, bool]:
    """Queue a received file. Returns its run, and whether that leads to any work.

    A file is known by its content. One that was ingested is not ingested again, and one that
    failed continues in the same run, as on the command line.
    """
    # Two uploads of the same file at the same time must not become two runs.
    connection.execute(select(func.pg_advisory_xact_lock(UPLOAD_LOCK)))
    runs = connection.execute(
        select(RUNS.c.id, RUNS.c.status)
        .where(RUNS.c.source_sha256 == digest, RUNS.c.source_format == source.format.value)
        .order_by(RUNS.c.id.desc())
    ).all()
    for run in runs:
        if run.status is RunStatus.SUCCEEDED:
            return run.id, False
    if runs:
        run_id, status = runs[0]
        waiting = path_of(folder, run_id, source.format).exists()
        if status is RunStatus.FAILED:
            connection.execute(
                update(RUNS)
                .where(RUNS.c.id == run_id)
                .values(status=RunStatus.PENDING, finished_at=None, error=None)
            )
        elif waiting:
            return run_id, False
    else:
        run_id = connection.scalars(
            insert(RUNS)
            .values(
                source_name=source.name, source_format=source.format.value, source_sha256=digest
            )
            .returning(RUNS.c.id)
        ).one()
    # Before the commit, so that the worker never sees a waiting run without its file.
    received.replace(path_of(folder, run_id, source.format))
    return run_id, True


def next_upload(engine: Engine, folder: Path) -> tuple[int, Source] | None:
    """The oldest upload that still needs work. Clears away what is over or cannot succeed."""
    stored = [int(path.stem) for path in folder.iterdir() if path.stem.isdecimal()]
    with engine.connect() as connection:
        runs = connection.execute(
            select(RUNS)
            .where(or_(RUNS.c.status == RunStatus.PENDING, RUNS.c.id.in_(stored)))
            .order_by(RUNS.c.id)
        ).all()
    for run in runs:
        path = path_of(folder, run.id, run.source_format)
        if run.status is RunStatus.PENDING and not path.exists():
            _give_up(engine, run)
        elif run.status is RunStatus.SUCCEEDED or _tried_enough(run):
            if run.status is RunStatus.RUNNING:
                close_abandoned_runs(engine)
            discard(engine, folder, run.id, run.source_format)
        else:
            return run.id, Source(path, run.source_name, SourceFormat(run.source_format))
    return None


def _tried_enough(run: Row[Any]) -> bool:
    return run.status is not RunStatus.PENDING and run.attempts >= MAX_ATTEMPTS


def _give_up(engine: Engine, run: Row[Any]) -> None:
    now = func.now()
    with engine.begin() as connection:
        connection.execute(
            update(RUNS)
            .where(RUNS.c.id == run.id, RUNS.c.status == RunStatus.PENDING)
            .values(
                status=RunStatus.FAILED,
                started_at=func.coalesce(RUNS.c.started_at, now),
                finished_at=now,
                error=MISSING,
            )
        )


def discard(engine: Engine, folder: Path, run_id: int, source_format: str) -> None:
    """Delete the file of a run that is over, unless it was uploaded again in the meantime."""
    with engine.begin() as connection:
        connection.execute(select(func.pg_advisory_xact_lock(UPLOAD_LOCK)))
        status = connection.scalar(select(RUNS.c.status).where(RUNS.c.id == run_id))
        if status is not RunStatus.PENDING:
            path_of(folder, run_id, source_format).unlink(missing_ok=True)
