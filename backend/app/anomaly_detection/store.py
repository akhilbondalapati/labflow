"""Runs the detectors on the stored results and keeps the alerts up to date."""

import hashlib
import logging
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, Engine, Row, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as upsert

from app.anomaly_detection.alerts import SEVERITIES, Alert, find_alerts
from app.anomaly_detection.config import DetectionConfig
from app.anomaly_detection.observations import load
from app.models import DetectedAnomaly, ModelVersion

logger = logging.getLogger("labflow.anomaly_detection")

PURPOSE = "anomaly_detection"
NAME = "statistical"
# Raise this whenever the same data and settings would give different alerts.
VERSION = "1"
DETECTION_LOCK = 727_003  # migrations use 727001 and ingestion 727002


class DetectionBusyError(Exception):
    """Another process is looking for anomalies. Two at once could store an alert twice."""


@dataclass
class DetectionSummary:
    version: str
    checked_until: datetime | None = None  # None if there is no data
    tests: int = 0
    found: Counter[str] = field(default_factory=Counter)
    new: int = 0
    active: int = 0
    seconds: float = 0.0


def version_of(config: DetectionConfig) -> str:
    """Different settings give different alerts, so they count as another version."""
    return f"{VERSION}-{hashlib.sha256(config.model_dump_json().encode()).hexdigest()[:8]}"


def run_detection(engine: Engine, config: DetectionConfig) -> DetectionSummary:
    """Check everything that was ingested. Running it again adds only what is new."""
    began = time.perf_counter()
    summary = DetectionSummary(version_of(config))
    # One snapshot, so that an ingestion that runs at the same time cannot be half visible.
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
        if not connection.scalar(select(func.pg_try_advisory_xact_lock(DETECTION_LOCK))):
            raise DetectionBusyError("another anomaly detection is running")
        data = load(connection)
        if data is None:
            return summary
        alerts = find_alerts(data, config)
        summary.checked_until = data.at(data.hours)
        summary.tests = len(data.sample)
        model = _register(connection, config, summary)
        summary.new = _store(connection, model, alerts, summary.checked_until)
        connection.commit()
    summary.found.update(alert.category.value for alert in alerts)
    summary.active = sum(alert.resolved_at is None for alert in alerts)
    summary.seconds = time.perf_counter() - began
    logger.info(
        "anomalies detected",
        extra={"fields": {
            "version": summary.version, "tests": summary.tests, "alerts": len(alerts),
            "new": summary.new, "active": summary.active, "seconds": round(summary.seconds, 3),
        }},
    )  # fmt: skip
    return summary


def _register(connection: Connection, config: DetectionConfig, summary: DetectionSummary) -> int:
    now = {"last_run_at": func.now(), "checked_until": summary.checked_until}
    statement = upsert(ModelVersion).values(
        purpose=PURPOSE, name=NAME, version=summary.version,
        parameters=config.model_dump(mode="json"), **now,
    )  # fmt: skip
    statement = statement.on_conflict_do_update(
        index_elements=["purpose", "name", "version"], set_=now
    )
    return connection.execute(statement.returning(ModelVersion.id)).scalar_one()


def _place(alert: Any) -> tuple[str, int, int, int | None]:
    source = getattr(alert, "place", alert)
    return alert.category, source.laboratory_id, source.department_id, source.instrument_id


def _store(
    connection: Connection, model: int, alerts: Iterable[Alert], checked_until: datetime
) -> int:
    """Insert new alerts and follow up the ones that are known. Returns the number of new ones.

    A file that arrives late can move the hour at which an anomaly is found. An alert that
    overlaps a stored one of the same kind and place is therefore the same alert. What it said
    when it was raised is kept, because someone may have acted on it.
    """
    known: dict[Any, list[Row[Any]]] = {}
    for row in connection.execute(
        select(DetectedAnomaly.__table__).where(DetectedAnomaly.model_version_id == model)
    ):
        known.setdefault(_place(row), []).append(row)

    new: list[dict[str, Any]] = []
    seen: dict[int, list[Alert]] = {}
    for alert in alerts:
        match = next((old for old in known.get(_place(alert), []) if _overlap(old, alert)), None)
        if match is None:
            new.append(_as_row(alert, model))
        else:
            seen.setdefault(match.id, []).append(alert)
    if new:
        connection.execute(insert(DetectedAnomaly), new)

    for old in (row for rows in known.values() for row in rows):
        now = seen.get(old.id)
        if now:
            ends = [alert.resolved_at for alert in now]
            changes = {
                "resolved_at": None if None in ends else max(e for e in ends if e),
                "severity": max((alert.severity for alert in now), key=SEVERITIES.index),
                "evidence": old.evidence
                | {"peak": max((a.evidence["peak"] for a in now), key=lambda p: p["score"])},
                "series": min(now, key=lambda a: a.detected_at).series,
            }
        elif old.resolved_at is None:
            # Corrected or additional data no longer supports it.
            later = old.detected_at + timedelta(hours=1)
            changes = {"resolved_at": max(checked_until, later)}
        else:
            continue
        if any(getattr(old, name) != value for name, value in changes.items()):
            connection.execute(
                update(DetectedAnomaly).where(DetectedAnomaly.id == old.id).values(changes)
            )
    return len(new)


def _overlap(old: Row[Any], alert: Alert) -> bool:
    # By the time they lasted, not by the data behind them: a window of three days can reach back
    # into an earlier anomaly that was already over.
    return (old.resolved_at is None or alert.detected_at < old.resolved_at) and (
        alert.resolved_at is None or old.detected_at < alert.resolved_at
    )


def _as_row(alert: Alert, model: int) -> dict[str, Any]:
    category, laboratory, department, instrument = _place(alert)
    return {
        "model_version_id": model, "category": category, "severity": alert.severity,
        "laboratory_id": laboratory, "department_id": department, "instrument_id": instrument,
        "window_start": alert.window_start, "window_end": alert.window_end,
        "detected_at": alert.detected_at, "resolved_at": alert.resolved_at,
        "score": alert.score, "observed": alert.observed, "expected": alert.expected,
        "evidence": alert.evidence, "series": alert.series,
    }  # fmt: skip
