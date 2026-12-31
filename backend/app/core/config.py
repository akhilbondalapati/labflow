"""Application settings, read from LABFLOW_* environment variables."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, PostgresDsn, UrlConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

# Only psycopg 3 is accepted: the ingestion pipeline relies on its COPY support.
DatabaseUrl = Annotated[PostgresDsn, UrlConstraints(allowed_schemes=["postgresql+psycopg"])]


class Settings(BaseSettings):
    # hide_input_in_errors keeps the database password out of validation errors.
    model_config = SettingsConfigDict(
        env_prefix="LABFLOW_", frozen=True, extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # No default: a missing database URL must stop the process at startup.
    database_url: DatabaseUrl = Field(repr=False)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_s: float = Field(default=5.0, gt=0)
    db_connect_timeout_s: int = Field(default=3, ge=2)
    db_statement_timeout_ms: int = Field(default=10_000, ge=1)

    # Shared by the API, which receives files, and the worker, which ingests and deletes them.
    upload_dir: Path = Path("../data/uploads")
    max_upload_mb: int = Field(default=250, ge=1)

    # Saved benchmark results, which are part of the repository and not of the database.
    results_dir: Path = Path("../benchmarks/results")
