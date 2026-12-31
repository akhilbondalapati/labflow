"""Stored alerts of the anomaly detection."""

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import Row, Select, or_, select, tuple_

from app.api.dependencies import (
    AnomalyQuery,
    Database,
    Identifier,
    department_id,
    instrument_id,
    laboratory_id,
    midnight,
)
from app.models import Department, DetectedAnomaly, Instrument, Laboratory, ModelVersion
from app.models.analysis import Category
from app.schemas.anomalies import AnomalyDetail, AnomalyItem, AnomalyPage, AnomalyPoint, Detector

router = APIRouter(prefix="/anomalies", tags=["anomalies"])

MAX_RELATED = 20
UNITS = {
    Category.WORKLOAD: "samples",
    Category.QUEUE_LENGTH: "tests waiting",
    Category.TURNAROUND_TIME: "minutes per test",
    Category.PERFORMANCE_DEGRADATION: "minutes per test",
    Category.FAILURE_RATE: "share of tests",
    Category.REJECTION_RATE: "share of rows",
    Category.MEASUREMENT_SHIFT: "share of results",
    Category.INSTRUMENT_OUTAGE: "tests started elsewhere",
}


def _alerts() -> Select[Any]:
    # The series is only needed for a single alert, and most of its size.
    columns = [column for column in DetectedAnomaly.__table__.c if column.name != "series"]
    return (
        select(
            *columns,
            Laboratory.code.label("laboratory"),
            Department.name.label("department"),
            Instrument.code.label("instrument"),
        )
        .join(Laboratory, Laboratory.id == DetectedAnomaly.laboratory_id)
        .join(Department, Department.id == DetectedAnomaly.department_id)
        .outerjoin(Instrument, Instrument.id == DetectedAnomaly.instrument_id)
    )


def _fields(row: Row[Any]) -> dict[str, Any]:
    return dict(row._mapping) | {"summary": row.evidence["summary"], "unit": UNITS[row.category]}


def _points(series: dict[str, Any] | None) -> list[AnomalyPoint] | None:
    if series is None:
        return None
    start = datetime.fromisoformat(series["start"])
    return [
        AnomalyPoint(
            at=start + timedelta(hours=hour), observed=observed, expected=expected, score=score
        )
        for hour, (observed, expected, score) in enumerate(
            zip(series["observed"], series["expected"], series["score"], strict=True)
        )
    ]


@router.get("")
def list_anomalies(connection: Database, query: Annotated[AnomalyQuery, Query()]) -> AnomalyPage:
    """Alerts of the latest detection run, the most recent first."""
    laboratory = laboratory_id(connection, query.laboratory)
    department = department_id(connection, query.department)
    instrument = instrument_id(connection, query.instrument)
    # Trying other settings adds a second set of alerts. Mixing them would show things twice.
    detector = connection.execute(
        select(ModelVersion.__table__)
        .where(ModelVersion.purpose == "anomaly_detection", ModelVersion.last_run_at.is_not(None))
        .order_by(ModelVersion.last_run_at.desc(), ModelVersion.id.desc())
        .limit(1)
    ).one_or_none()
    if detector is None:
        return AnomalyPage(items=[], next_after=None, detector=None)

    alert = DetectedAnomaly
    wanted = _alerts().where(alert.model_version_id == detector.id)
    for column, value in (
        (alert.laboratory_id, laboratory),
        (alert.department_id, department),
        (alert.instrument_id, instrument),
        (alert.category, query.category),
        (alert.severity, query.severity),
    ):
        if value is not None:
            wanted = wanted.where(column == value)
    if query.active is not None:
        open_ = alert.resolved_at.is_(None)
        wanted = wanted.where(open_ if query.active else ~open_)
    if query.start_date:
        wanted = wanted.where(alert.detected_at >= midnight(query.start_date))
    if query.end_date:
        wanted = wanted.where(alert.detected_at < midnight(query.end_date + timedelta(days=1)))
    if query.after is not None:
        # A late file can add an alert for an earlier time, so ids are not in order of time.
        last = select(alert.detected_at).where(alert.id == query.after).scalar_subquery()
        wanted = wanted.where(tuple_(alert.detected_at, alert.id) < tuple_(last, query.after))
    rows = connection.execute(
        wanted.order_by(alert.detected_at.desc(), alert.id.desc()).limit(query.limit + 1)
    ).all()
    items = [AnomalyItem(**_fields(row)) for row in rows[: query.limit]]
    return AnomalyPage(
        items=items,
        next_after=items[-1].id if len(rows) > query.limit else None,
        detector=Detector.model_validate(detector, from_attributes=True),
    )


@router.get("/{anomaly_id}")
def get_anomaly(connection: Database, anomaly_id: Identifier) -> AnomalyDetail:
    """One alert with its evidence, and what else was unusual in the department."""
    alert = DetectedAnomaly
    row = connection.execute(
        _alerts().add_columns(alert.series).where(alert.id == anomaly_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "There is no such anomaly.")
    detector = connection.execute(
        select(ModelVersion.__table__).where(ModelVersion.id == row.model_version_id)
    ).one()
    # Shown to help find the cause: an outage, for example, is often followed by a queue.
    before_end = [] if row.resolved_at is None else [alert.window_start < row.resolved_at]
    related = connection.execute(
        _alerts()
        .where(
            alert.id != row.id,
            alert.model_version_id == row.model_version_id,
            alert.laboratory_id == row.laboratory_id,
            alert.department_id == row.department_id,
            or_(alert.resolved_at.is_(None), alert.resolved_at > row.window_start),
            *before_end,
        )
        .order_by(alert.detected_at, alert.id)
        .limit(MAX_RELATED)
    )
    known = {"summary", "peak"}
    return AnomalyDetail(
        **_fields(row) | {"series": _points(row.series)},
        details={k: v for k, v in row.evidence.items() if k not in known},
        peak=row.evidence["peak"],
        detector=Detector.model_validate(detector, from_attributes=True),
        rule=detector.parameters[row.category],
        related=[AnomalyItem(**_fields(other)) for other in related],
    )
