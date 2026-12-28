from datetime import datetime

from pydantic import BaseModel

from app.models.ingestion import RunStatus
from app.models.results import InstrumentStatus, ProcessingStatus, QcStatus


class InstrumentItem(BaseModel):
    code: str
    laboratory: str
    department: str


class SampleItem(BaseModel):
    code: str
    laboratory: str
    collected_at: datetime
    arrived_at: datetime
    tests: int
    open_tests: int


class SampleTest(BaseModel):
    record_id: str
    test: str
    category: str
    department: str
    status: ProcessingStatus
    started_at: datetime | None
    completed_at: datetime | None
    value: float | None
    unit: str
    reference_low: float | None
    reference_high: float | None
    qc_status: QcStatus | None
    instrument: str | None
    instrument_status: InstrumentStatus | None
    reagent_batch: str | None


class SampleDetail(BaseModel):
    code: str
    laboratory: str
    collected_at: datetime
    arrived_at: datetime
    results: list[SampleTest]


class IngestionJob(BaseModel):
    """One source file. received = accepted + rejected + duplicates."""

    id: int
    source_name: str
    source_format: str
    source_sha256: str
    status: RunStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    received: int
    accepted: int
    rejected: int
    duplicates: int
    attempts: int
    active_seconds: float
    records_per_second: float | None
    error: str | None


class IngestionJobDetail(IngestionJob):
    reasons: dict[str, int]


class FieldProblem(BaseModel):
    code: str
    field: str | None = None


class RejectedRow(BaseModel):
    source_line: int
    reason: str
    errors: list[FieldProblem]
    raw: str
    raw_truncated: bool
