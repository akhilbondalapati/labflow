"""Database tables. Importing this package registers all of them on Base.metadata."""

from app.models.analysis import (
    Category,
    DetectedAnomaly,
    ForecastRun,
    ForecastSeries,
    Measure,
    ModelVersion,
    Severity,
    WorkloadForecast,
)
from app.models.base import Base
from app.models.ingestion import IngestionRun, RejectedRecord, RunStatus
from app.models.reference import (
    Department,
    Instrument,
    Laboratory,
    ReagentBatch,
    TestDefinition,
    UnitConversion,
)
from app.models.results import InstrumentStatus, ProcessingStatus, QcStatus, Sample, TestResult

__all__ = [
    "Base",
    "Category",
    "Department",
    "DetectedAnomaly",
    "ForecastRun",
    "ForecastSeries",
    "IngestionRun",
    "Instrument",
    "InstrumentStatus",
    "Laboratory",
    "Measure",
    "ModelVersion",
    "ProcessingStatus",
    "QcStatus",
    "ReagentBatch",
    "RejectedRecord",
    "RunStatus",
    "Sample",
    "Severity",
    "TestDefinition",
    "TestResult",
    "UnitConversion",
    "WorkloadForecast",
]
