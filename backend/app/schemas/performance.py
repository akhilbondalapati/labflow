from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class MeasuredOn(BaseModel):
    """The circumstances of a benchmark. Without them, its numbers mean little."""

    date: date
    where: str = Field(description="local or deployed, and what else was running")
    settings: str
    cpu: str
    cpu_cores: int
    memory_gb: int
    operating_system: str
    docker: str
    postgresql: str
    python: str
    commit: str = Field(description="version of the code that was measured")
    power: str = Field(description="battery or mains, or empty if unknown")


class IngestionMeasurement(BaseModel):
    """The same ingestion, repeated. Speeds are the median run and the two extremes."""

    name: str
    records: int
    seconds: list[float] = Field(description="every run, in the order in which they were made")
    records_per_second: int
    slowest: int
    fastest: int
    python_cpu_seconds: float
    database_cpu_seconds: float | None
    peak_memory_mb: int = Field(description="of the ingesting process, without PostgreSQL")
    stored_mb: float = Field(description="tables and indexes that grow with the data")


class IngestionBenchmark(BaseModel):
    measured_on: MeasuredOn
    file_sizes: list[IngestionMeasurement]
    ways_of_writing: list[IngestionMeasurement]
    batch_sizes: list[IngestionMeasurement]


class EndpointTimes(BaseModel):
    name: str
    requests: int
    errors: int
    p50_ms: float
    p95_ms: float
    p99_ms: float


class LoadScenario(BaseModel):
    name: str
    days: int
    clients: int = Field(description="each sends its next request as soon as it has an answer")
    requests_per_second: float
    endpoints: list[EndpointTimes]


class Way(BaseModel):
    name: str
    median_ms: float
    min_ms: float
    max_ms: float


class Comparison(BaseModel):
    """One question, answered in several ways."""

    question: str
    ways: list[Way]


class ApiBenchmark(BaseModel):
    measured_on: MeasuredOn
    test_results: int
    target_p95_ms: float
    scenarios: list[LoadScenario]
    first_answers: list[Comparison] = Field(description="with and without data in memory")
    daily_totals: list[Comparison] = Field(description="from all results, and as the API does it")


class IndexedQuery(BaseModel):
    name: str
    without_index_ms: float
    index: str | None = Field(
        description="null if the schema has none, because it helps too little"
    )
    with_index_ms: float | None
    index_mb: float | None


class IndexBenchmark(BaseModel):
    measured_on: MeasuredOn
    test_results: int
    queries: list[IndexedQuery]


class DetectionMethod(BaseModel):
    name: str
    in_use: bool
    precision: float
    recall: float
    f1: float
    f1_low: float = Field(description="95% interval")
    f1_high: float


class DetectionBenchmark(BaseModel):
    date: date
    datasets: int = Field(description="synthetic, and kept aside until everything was final")
    target_f1: float
    methods: list[DetectionMethod]


class ForecastMethod(BaseModel):
    name: str
    in_use: bool
    mape: float = Field(description="of all samples per day, one to seven days ahead")
    mape_low: float = Field(description="95% interval")
    mape_high: float
    relative_error: float = Field(description="over all places, 1 is as good as last week")


class ForecastScenario(BaseModel):
    name: str
    methods: list[ForecastMethod]


class ForecastBenchmark(BaseModel):
    date: date
    datasets: int
    target_mape: float
    scenarios: list[ForecastScenario]


class Goal(BaseModel):
    """A target that was set before anything was measured."""

    name: Literal[
        "records_ingested", "ingestion_speed", "response_time", "anomaly_f1", "forecast_mape"
    ]
    target: float
    more_is_better: bool
    measured: float
    met: bool


class Benchmarks(BaseModel):
    """Results of the benchmarks in the repository. A part is null if it was never measured."""

    goals: list[Goal]
    ingestion: IngestionBenchmark | None
    api: ApiBenchmark | None
    indexes: IndexBenchmark | None
    detection: DetectionBenchmark | None
    forecasts: ForecastBenchmark | None


class TableFigures(BaseModel):
    name: str
    rows: int
    table_bytes: int
    index_bytes: int


class IngestedSoFar(BaseModel):
    """All files that were ingested completely."""

    files: int
    records: int
    active_seconds: float
    records_per_second: float | None


class DatabaseFigures(BaseModel):
    database_bytes: int
    tables: list[TableFigures]
    ingestion: IngestedSoFar


class RouteTimes(BaseModel):
    method: str
    route: str = Field(description="without /api/v1", examples=["/samples/{code}"])
    requests: int
    server_errors: int
    p50_ms: float
    p95_ms: float
    p99_ms: float


class ResponseTimes(BaseModel):
    """Measured inside this API process. The way to the browser is not included."""

    since: datetime = Field(description="start of the process, which begins from nothing")
    kept: int = Field(description="at most this many of the latest requests count, per endpoint")
    routes: list[RouteTimes] = Field(description="the slowest first")
