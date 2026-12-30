"""Simulated datasets for the evaluations, each ingested into a database of its own."""

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, make_url, text

from app.core.config import Settings
from app.ingestion.catalog import DEFAULT_CATALOG, read_catalog, store_catalog
from app.ingestion.pipeline import ingest, ingestion_engine
from app.migrate import MigrationSettings, migrate

WORKERS = 5  # each needs about 1 GB
TEMPLATE = "labflow_evaluation"


def urls_of(database: str) -> tuple[str, str]:
    """The addresses of a database for its owner and for the API's restricted role."""
    urls = (os.environ["LABFLOW_MIGRATION_DATABASE_URL"], os.environ["LABFLOW_DATABASE_URL"])
    owner, api = (
        make_url(url).set(database=database).render_as_string(hide_password=False) for url in urls
    )
    return owner, api


@contextmanager
def database(name: str, template: str = "template1") -> Iterator[Engine]:
    """A database that replaces an earlier one of this name and is removed afterwards."""
    owner, api = urls_of(name)
    admin = create_engine(make_url(owner).set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = ingestion_engine(Settings.model_validate({"database_url": api}))
    drop = text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    try:
        with admin.connect() as connection:
            connection.execute(drop)
            connection.execute(text(f"CREATE DATABASE {name} TEMPLATE {template}"))
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(drop)
        admin.dispose()


@contextmanager
def template() -> Iterator[None]:
    """An empty LabFlow database. Copying it is safe to do several times at once, and migrating
    is not."""
    with database(TEMPLATE) as engine:
        owner, api = urls_of(TEMPLATE)
        migrate(MigrationSettings.model_validate(
            {"migration_database_url": owner, "database_url": api}))  # fmt: skip
        with engine.begin() as connection:
            store_catalog(connection, read_catalog(DEFAULT_CATALOG))
        engine.dispose()  # A database with open connections cannot be copied.
        yield


def generate(seed: int, out: Path) -> None:
    """The simulator is a separate project, so it runs as a separate program."""
    subprocess.run(
        ["uv", "run", "python", "-m", "labsim", "--seed", str(seed), "--out", str(out)],
        cwd=Path(__file__).parent.parent / "simulation",
        env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"},
        check=True, capture_output=True,
    )  # fmt: skip


@contextmanager
def ingested(seed: int, out: Path) -> Iterator[Engine]:
    """From the simulator to the database, the way that real data would go."""
    generate(seed, out)
    with database(f"{TEMPLATE}_{seed}", TEMPLATE) as engine:
        (run,) = ingest(engine, [out / "source" / "records.csv"])
        assert run.error is None, run.error
        yield engine
