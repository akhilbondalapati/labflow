"""Settings of the detectors. Any of them can be set in a TOML file, and unknown keys fail."""

import tomllib
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Rule(_Section):
    """When a detector raises an alert, and how serious it is.

    `threshold` asks how sure we are, in standard deviations. `least_effect` asks whether it
    matters: with enough data, even a difference of 2% is certain. Both must be reached. The
    severity depends only on the effect.
    """

    threshold: float = Field(gt=0, le=30)
    least_effect: float = Field(gt=0)
    medium: float
    high: float
    quiet_hours: int = Field(default=6, ge=1, description="without a finding, the alert is over")

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not self.least_effect <= self.medium <= self.high:
            raise ValueError("least_effect, medium and high must not decrease")
        return self


class DetectionConfig(_Section):
    baseline_days: int = Field(default=28, ge=7, le=366, description="past data to compare with")
    warmup_days: int = Field(
        default=14, ge=8, description="no alerts for a place before it has this much data"
    )

    daily_variation: float = Field(default=0.08, ge=0, le=1, description="ordinary, relative")
    reporting_lag_hours: int = Field(
        default=3, ge=0, le=48, description="a rejected row is dated by arrival, but known later"
    )

    prior_events: float = Field(
        default=10, gt=0, description="how much the rate of all places counts for one place"
    )

    # Effects are ratios (observed / expected), unless noted otherwise.
    workload: Rule = Rule(threshold=4.0, least_effect=1.3, medium=2.5, high=3.5)
    queue_length: Rule = Rule(threshold=20.0, least_effect=3.0, medium=10.0, high=20.0)
    turnaround_time: Rule = Rule(threshold=4.5, least_effect=1.25, medium=1.6, high=2.2)
    performance_degradation: Rule = Rule(
        threshold=4.0, least_effect=1.06, medium=1.25, high=1.5, quiet_hours=48
    )
    failure_rate: Rule = Rule(threshold=4.0, least_effect=3.0, medium=15.0, high=30.0)
    rejection_rate: Rule = Rule(threshold=4.0, least_effect=2.0, medium=8.0, high=15.0)
    measurement_shift: Rule = Rule(
        threshold=4.5, least_effect=3.0, medium=6.0, high=12.0, quiet_hours=48
    )
    # Effect: hours without a single start.
    instrument_outage: Rule = Rule(threshold=3.0, least_effect=1.0, medium=3.0, high=6.0)

    @model_validator(mode="after")
    def _check_warmup(self) -> Self:
        if self.warmup_days > self.baseline_days:
            raise ValueError("warmup_days must not exceed baseline_days")
        return self


def load_config(path: Path | None = None) -> DetectionConfig:
    values: dict[str, Any] = tomllib.loads(path.read_text()) if path else {}
    defaults = DetectionConfig().model_dump()
    for name, value in values.items():
        # A file may change one number of a rule without repeating the others.
        if isinstance(value, dict) and isinstance(defaults.get(name), dict):
            values[name] = defaults[name] | value
    return DetectionConfig.model_validate(values)
