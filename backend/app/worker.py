"""Ingests uploaded files, one after another: python -m app.worker

A process of its own, so that ingestion does not compete with the API for its threads and
connections, and can be stopped or crash without it.
"""

import logging
import signal
import sys
import time
from pathlib import Path
from threading import Event

from sqlalchemy import Engine

from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.store import DetectionBusyError, run_detection
from app.core.config import Settings
from app.core.logging import configure_logging
from app.forecasting.config import ForecastConfig
from app.forecasting.store import ForecastBusyError, run_forecast
from app.ingestion.catalog import (
    DEFAULT_CATALOG,
    CatalogError,
    load_catalog,
    read_catalog,
    store_catalog,
)
from app.ingestion.jobs import RECEIVING, discard, next_upload
from app.ingestion.pipeline import (
    DATABASE_ERRORS,
    IngestionBusyError,
    ingest_sources,
    ingestion_engine,
)

logger = logging.getLogger("labflow.worker")

POLL_SECONDS = 1.0
PAUSE_SECONDS = 5.0  # after a failure, which is probably an outage
DAY = 86_400
BUSY = (IngestionBusyError, DetectionBusyError, ForecastBusyError)


def work(engine: Engine, folder: Path, stop: Event) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    remove_unfinished(folder)
    prepared = changed = False
    while not stop.is_set():
        pause = POLL_SECONDS
        try:
            if not prepared:
                ensure_catalog(engine)
                prepared = True
            if ingest_next(engine, folder):
                changed = True
                continue
            if changed:
                # Once for all files that were waiting, not after each one.
                analyse(engine)
                changed = False
        except BUSY as error:
            logger.info("waiting", extra={"fields": {"reason": str(error)}})
        except (*DATABASE_ERRORS, OSError) as error:
            # The file is still there, so the next round continues with it.
            cause = getattr(error, "orig", None) or error
            logger.warning("interrupted", extra={"fields": {"error": type(cause).__name__}})
            pause = PAUSE_SECONDS
        stop.wait(pause)


def ingest_next(engine: Engine, folder: Path) -> bool:
    upload = next_upload(engine, folder)
    if upload is None:
        return False
    run_id, source = upload
    # If this raises, the file stays for another attempt. A file that cannot be read does not
    # raise. Its run says why, and trying again would not help.
    list(ingest_sources(engine, [source]))
    discard(engine, folder, run_id, source.format)
    return True


def analyse(engine: Engine) -> None:
    run_detection(engine, DetectionConfig())
    run_forecast(engine, ForecastConfig())


def ensure_catalog(engine: Engine) -> None:
    """Without a catalog, every row would be refused. An existing one is left alone."""
    with engine.begin() as connection:
        try:
            load_catalog(connection)
        except CatalogError:
            store_catalog(connection, read_catalog(DEFAULT_CATALOG))


def remove_unfinished(folder: Path) -> None:
    """The API removes them itself, unless it was killed. A recent one may still be growing."""
    for path in folder.glob(f"{RECEIVING}*"):
        if path.stat().st_mtime < time.time() - DAY:
            path.unlink(missing_ok=True)


def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    # Without this, a container ignores the request to stop until it is killed. An ingestion ends
    # at once, which undoes only its current batch, and continues after the next start.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    engine = ingestion_engine(settings, "labflow-worker")
    logger.info("waiting for uploads", extra={"fields": {"folder": str(settings.upload_dir)}})
    try:
        work(engine, settings.upload_dir, Event())
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
