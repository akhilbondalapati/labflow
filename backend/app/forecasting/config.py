"""Settings of the forecast. Any of them can be set in a TOML file, and unknown keys fail."""

import tomllib
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

WEEK = 7
HORIZON = 7  # days ahead
WARMUP = 4 * WEEK  # the least data for one forecast: every weekday four times


class ForecastConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    half_life_days: float = Field(
        default=7, gt=0, le=365, description="after this time, a day counts half as much"
    )
    pattern_weeks: int = Field(
        default=26, ge=4, le=104, description="past weeks behind the weekday pattern"
    )
    coverage: float = Field(
        default=0.9, ge=0.5, le=0.95, description="intended share of days inside the interval"
    )
    calibration_days: int = Field(
        default=56, ge=28, le=366, description="past days whose errors set the interval's width"
    )
    min_history_days: int = Field(
        default=56, ge=WARMUP + 28, le=366, description="no forecast for a place with less data"
    )

    @model_validator(mode="after")
    def _check_half_life(self) -> Self:
        if self.half_life_days > self.pattern_weeks * WEEK:
            raise ValueError("half_life_days must not exceed pattern_weeks")
        return self


def load_config(path: Path | None = None) -> ForecastConfig:
    return ForecastConfig.model_validate(tomllib.loads(path.read_text()) if path else {})
