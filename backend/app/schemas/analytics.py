from datetime import date, datetime

from pydantic import BaseModel, Field

from app.schemas.common import Page, Period


class Distribution(BaseModel):
    """Minutes. All null when there is nothing to measure."""

    mean: float | None
    median: float | None
    p95: float | None


class Backlog(BaseModel):
    """Tests that had arrived but not ended at one moment."""

    as_of: datetime
    waiting: int | None = Field(
        description="null with an instrument filter, because a waiting test has no instrument"
    )
    running: int


class Overview(BaseModel):
    period: Period
    arrived: int = Field(description="accepted tests, by the day they arrived")
    completed: int
    failed: int
    samples_processed: int = Field(description="samples with at least one test that ended")
    completed_per_hour: float
    turnaround_minutes: Distribution
    backlog: Backlog = Field(description="at the end of the period")
    utilization: float | None = Field(description="mean over instruments, from 0 to 1")
    rejected: int | None = Field(
        description="null with a test category filter, because a damaged row may not name its test"
    )
    acceptance_rate: float | None = Field(description="arrived / (arrived + rejected)")


class ThroughputPoint(BaseModel):
    start: datetime
    arrived: int
    completed: int
    failed: int
    backlog: int | None = Field(
        description="open tests at the end of the interval; null when split or filtered by"
        " instrument, because a waiting test has no instrument"
    )


class ThroughputSeries(BaseModel):
    group: str | None = Field(description="null when the response is not grouped")
    points: list[ThroughputPoint]


class Throughput(BaseModel):
    period: Period
    series: list[ThroughputSeries]


class TurnaroundGroup(BaseModel):
    group: str | None = Field(description="null for all tests together")
    tests: int
    turnaround_minutes: Distribution = Field(description="arrival to completion")
    waiting_minutes: Distribution = Field(description="arrival to start")
    processing_minutes: Distribution = Field(description="start to completion")


class TurnaroundBin(BaseModel):
    from_minutes: float
    to_minutes: float | None = Field(description="excluded; null for the open last bin")
    tests: int


class TurnaroundTimes(BaseModel):
    """Completed tests, counted on the day they were completed."""

    period: Period
    overall: TurnaroundGroup
    groups: list[TurnaroundGroup]
    histogram: list[TurnaroundBin]


class InstrumentUtilization(BaseModel):
    instrument: str
    laboratory: str
    department: str
    busy_minutes: float = Field(description="time with at least one test running")
    utilization: float = Field(description="busy time / length of the period, from 0 to 1")
    completed: int
    failed: int
    error_rate: float | None = Field(description="failed / (completed + failed)")


class Utilization(Page[InstrumentUtilization]):
    period: Period


class RejectionReason(BaseModel):
    reason: str
    rejected: int


class DailyQuality(BaseModel):
    day: date
    accepted: int
    rejected: int


class DataQuality(BaseModel):
    period: Period
    accepted: int
    rejected: int
    acceptance_rate: float | None
    reasons: list[RejectionReason]
    daily: list[DailyQuality]
    unattributed: int = Field(
        description="further rejected rows that might belong here, but are too damaged to tell"
    )


class TestCategory(BaseModel):
    __test__ = False  # not a test class, whatever pytest thinks

    name: str
    departments: list[str] = Field(description="the departments that offer these tests")


class FilterOptions(BaseModel):
    """What the analytics can be filtered by. Instruments have their own list."""

    laboratories: list[str]
    departments: list[str]
    test_categories: list[TestCategory]
    data: Period | None = Field(description="first and last day with samples")
