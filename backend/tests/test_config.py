import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import __version__
from app.core.config import Settings
from tests.conftest import UNREACHABLE_URL, make_settings


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LABFLOW_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        Settings()


def test_settings_are_read_from_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABFLOW_DATABASE_URL", UNREACHABLE_URL)
    monkeypatch.setenv("LABFLOW_DB_POOL_SIZE", "12")
    assert Settings().db_pool_size == 12


@pytest.mark.parametrize("scheme", ["postgresql", "postgresql+psycopg2", "mysql"])
def test_other_drivers_are_rejected_without_leaking_the_password(scheme: str) -> None:
    with pytest.raises(ValidationError) as error:
        make_settings(f"{scheme}://labflow:s3cret-pw@localhost/labflow")
    assert "s3cret-pw" not in str(error.value)


def test_password_is_not_in_settings_repr() -> None:
    assert "s3cret-pw" not in repr(make_settings(UNREACHABLE_URL))


@pytest.mark.parametrize(
    ("name", "value"),
    [("db_pool_size", 0), ("db_statement_timeout_ms", 0), ("log_level", "LOUD")],
)
def test_out_of_range_values_are_rejected(name: str, value: object) -> None:
    with pytest.raises(ValidationError):
        make_settings(UNREACHABLE_URL, **{name: value})


def test_version_matches_pyproject() -> None:
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["version"] == __version__
