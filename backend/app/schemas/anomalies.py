from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.analysis import Category, Severity
from app.schemas.common import Page


class Detector(BaseModel):
    """The method that raised the alerts. Other settings count as another version."""

    name: str
    version: str
    checked_until: datetime | None = Field(description="the data was checked up to this moment")


class AnomalyItem(BaseModel):
    id: int
    category: Category
    severity: Severity
    laboratory: str
    department: str
    instrument: str | None = Field(description="null if the whole department is affected")
    detected_at: datetime
    resolved_at: datetime | None = Field(description="null while the anomaly lasts")
    summary: str
    score: float = Field(description="standard deviations above normal, at most 30")
    observed: float
    expected: float
    unit: str = Field(description="of observed and expected", examples=["minutes per test"])


class AnomalyPage(Page[AnomalyItem]):
    detector: Detector | None = Field(description="null if the data was never checked")


class Peak(BaseModel):
    """The hour at which the anomaly was strongest."""

    at: datetime
    score: float
    observed: float
    expected: float


class AnomalyPoint(BaseModel):
    """What the detector saw at a full hour, looking back over the hours of its window."""

    at: datetime
    observed: float | None = Field(description="null if there was nothing to measure")
    expected: float | None
    score: float | None = Field(description="null if another alert covers this")


class AnomalyDetail(AnomalyItem):
    window_start: datetime = Field(description="start of the data behind the alert")
    window_end: datetime
    details: dict[str, float] = Field(description="further numbers behind the summary")
    peak: Peak
    detector: Detector
    rule: dict[str, Any] = Field(description="the thresholds that applied")
    series: list[AnomalyPoint] | None = Field(
        description="every hour from a week before the alert to a day after it. null if it was"
        " found before LabFlow stored this, until the next detection"
    )
    related: list[AnomalyItem] = Field(
        description="other alerts in the same department at the same time, at most 20"
    )
