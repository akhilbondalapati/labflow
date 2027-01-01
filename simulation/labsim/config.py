"""Simulation parameters. Any of them can be set in a TOML file, and unknown keys fail."""

import tomllib
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Rate = Annotated[float, Field(ge=0, le=0.5)]
PerMonth = Annotated[float, Field(ge=0, le=10)]


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Workload(_Section):
    samples_per_weekday: float = Field(default=150, gt=0, description="per laboratory")
    saturday_factor: float = Field(default=0.50, ge=0)
    sunday_factor: float = Field(default=0.35, ge=0)
    annual_growth: float = Field(default=0.10, gt=-1)
    daily_noise: float = Field(default=0.06, ge=0, description="log-sd of day-to-day demand")
    transport_minutes: float = Field(default=35, gt=0, description="median collection to arrival")


class Operations(_Section):
    channel_multiplier: int = Field(default=1, ge=1, description="scales instrument capacity")
    run_time_spread: float = Field(default=0.12, ge=0, description="log-sd of run time")
    failure_rate: Rate = 0.008
    maintenance_minutes: int = Field(default=45, ge=0, description="weekly, per instrument")
    analytical_cv: float = Field(default=0.02, gt=0, description="measurement imprecision")
    batch_days: tuple[int, int] = (10, 20)
    batch_bias_sd: float = Field(default=0.006, ge=0, description="ordinary lot-to-lot variation")

    @model_validator(mode="after")
    def _check_batch_days(self) -> Self:
        if not 1 <= self.batch_days[0] <= self.batch_days[1]:
            raise ValueError("batch_days must be an increasing pair starting at 1 or more")
        return self


class Episodes(_Section):
    """Operational anomalies, as expected episodes per laboratory per 30 days."""

    prevalence: float = Field(default=1.0, ge=0, le=5, description="scales every rate below")
    workload_spike: PerMonth = 1.0
    processing_slowdown: PerMonth = 1.0
    instrument_outage: PerMonth = 0.8
    error_burst: PerMonth = 1.0
    rejection_surge: PerMonth = 0.8
    performance_degradation: PerMonth = 0.35
    measurement_drift: PerMonth = 0.35
    reagent_shift: PerMonth = 0.25


class Faults(_Section):
    """Data-quality problems, as a fraction of completed records."""

    prevalence: float = Field(default=1.0, ge=0, le=5, description="scales every rate below")
    duplicate_exact: Rate = 0.008
    duplicate_conflicting: Rate = 0.002
    missing_field: Rate = 0.005
    invalid_timestamp: Rate = 0.003
    event_order: Rate = 0.003
    impossible_duration: Rate = 0.003
    unknown_unit: Rate = 0.002
    non_numeric_result: Rate = 0.002
    truncated_row: Rate = 0.002
    # Unusual, but valid once normalized. A correct pipeline accepts these.
    alternative_unit: Rate = 0.010
    offset_timestamp: Rate = 0.010
    late_delivery: Rate = 0.010

    def rates(self) -> dict[str, float]:
        values = self.model_dump(exclude={"prevalence"})
        return {name: rate * self.prevalence for name, rate in values.items()}

    @model_validator(mode="after")
    def _check_total(self) -> Self:
        if sum(self.rates().values()) > 0.8:
            raise ValueError("fault rates times prevalence add up to more than 0.8")
        return self


class SimulationConfig(_Section):
    seed: int = Field(default=42, ge=0)
    start: date = date(2026, 1, 1)
    days: int = Field(default=180, ge=1, le=3650)
    laboratories: int = Field(default=3, ge=1, le=99)
    first_id: int = Field(default=1, ge=1, description="where records and samples start to count")
    workload: Workload = Workload()
    operations: Operations = Operations()
    episodes: Episodes = Episodes()
    faults: Faults = Faults()


def load_config(path: Path | None = None, **overrides: Any) -> SimulationConfig:
    """Defaults, then the TOML file, then any override that is not None."""
    values = tomllib.loads(path.read_text()) if path else {}
    values |= {key: value for key, value in overrides.items() if value is not None}
    return SimulationConfig.model_validate(values)
