from pathlib import Path
from typing import Any

import pytest

from labsim.config import SimulationConfig, load_config
from labsim.simulate import Simulation, simulate

CONFIGS = Path(__file__).parents[1] / "configs"
OPERATIONAL = (
    "workload_spike", "processing_slowdown", "instrument_outage", "error_burst",
    "rejection_surge", "performance_degradation", "measurement_drift", "reagent_shift",
)  # fmt: skip


def only(kind: str | None = None, rate: float = 2.0, **values: Any) -> SimulationConfig:
    """A configuration with a single kind of episode, or none, and no data faults."""
    episodes = dict.fromkeys(OPERATIONAL, 0.0) | ({kind: rate} if kind else {})
    return load_config(None, episodes=episodes, faults={"prevalence": 0}, **values)


@pytest.fixture(scope="session")
def default_simulation() -> Simulation:
    return simulate(load_config())
