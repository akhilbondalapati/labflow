from pathlib import Path

import pytest
from pydantic import ValidationError

from labsim.config import load_config
from tests.conftest import CONFIGS


@pytest.mark.parametrize("path", sorted(CONFIGS.glob("*.toml")), ids=lambda p: p.stem)
def test_shipped_configurations_are_valid(path: Path) -> None:
    load_config(path)


def test_overrides_win_over_the_file(tmp_path: Path) -> None:
    path = tmp_path / "c.toml"
    path.write_text("seed = 1\ndays = 30\n")
    config = load_config(path, seed=9, days=None)
    assert (config.seed, config.days) == (9, 30)


@pytest.mark.parametrize(
    "values",
    [
        {"dais": 30},
        {"faults": {"missing_feild": 0.1}},
        {"days": 0},
        {"faults": {"missing_field": 0.9}},
        {"faults": {"missing_field": 0.5, "event_order": 0.5}},
        {"operations": {"batch_days": (20, 10)}},
    ],
)
def test_mistakes_are_rejected(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        load_config(None, **values)
