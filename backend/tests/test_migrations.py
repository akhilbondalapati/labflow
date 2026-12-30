"""Migrations: they match the models, they reverse cleanly, and they restrict the API."""

from collections.abc import Iterator

import psycopg
import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import URL, Connection, Engine, create_engine, make_url, text
from sqlalchemy.exc import ProgrammingError

from app.migrate import MigrationSettings, alembic_config, migrate
from app.models import Base
from tests.conftest import recreate_database

pytestmark = pytest.mark.integration

# Everything that defines the schema, as PostgreSQL itself describes it.
CATALOG = """
SELECT 'column' AS kind, c.relname || '.' || a.attname AS name,
       concat_ws(' ', format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attidentity,
                 pg_get_expr(d.adbin, d.adrelid)) AS definition
FROM pg_class c
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
UNION ALL
SELECT 'constraint', conname, pg_get_constraintdef(oid)
FROM pg_constraint WHERE connamespace = 'public'::regnamespace
UNION ALL
SELECT 'index', indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'
UNION ALL
SELECT 'enum', t.typname, string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)
FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid GROUP BY t.typname
"""


# The models do not describe these.
ROUTINES = """
UNION ALL
SELECT 'function', proname, pg_get_functiondef(oid)
FROM pg_proc WHERE pronamespace = 'public'::regnamespace
UNION ALL
SELECT 'trigger', tgname, pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal
"""


def catalog(connection: Connection, more: str = "") -> dict[tuple[str, str], str]:
    rows = connection.execute(text(CATALOG + more))
    return {(r.kind, r.name): r.definition for r in rows if "alembic_version" not in r.name}


@pytest.fixture
def url(database_url: str) -> URL:
    """An empty database of its own, since these tests create and drop everything."""
    url = make_url(database_url).set(database="labflow_migrations_test")
    recreate_database(url)
    return url


@pytest.fixture
def engine(url: URL) -> Iterator[Engine]:
    engine = create_engine(url)
    yield engine
    engine.dispose()


def test_migrations_produce_exactly_the_schema_in_the_models(engine: Engine) -> None:
    """Alembic's own comparison ignores check constraints, so the catalogs are compared."""
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "head")
        migrated = catalog(connection)
        command.downgrade(alembic_config(connection), "base")
        Base.metadata.create_all(connection)
        assert migrated == catalog(connection)
    assert len(migrated) > 150


def test_every_migration_reverses_completely(engine: Engine) -> None:
    with engine.begin() as connection:
        config = alembic_config(connection)
        revisions = list(ScriptDirectory.from_config(config).walk_revisions())[::-1]
        before = catalog(connection, ROUTINES)
        assert before == {}
        for revision in revisions:
            command.upgrade(config, revision.revision)
            after = catalog(connection, ROUTINES)
            assert after != before
            command.downgrade(config, "-1")
            assert catalog(connection, ROUTINES) == before
            command.upgrade(config, revision.revision)
            assert catalog(connection, ROUTINES) == after
            before = after


def test_runs_from_before_attempts_were_counted_get_one(engine: Engine) -> None:
    with engine.begin() as connection:
        config = alembic_config(connection)
        command.upgrade(config, "0002")
        connection.execute(
            text("""
            INSERT INTO ingestion_runs (source_name, source_format, source_sha256, status,
                                        started_at, finished_at)
            VALUES ('waiting', 'csv', repeat('0', 64), 'pending', NULL, NULL),
                   ('killed', 'csv', repeat('0', 64), 'running', now(), NULL),
                   ('done', 'csv', repeat('0', 64), 'succeeded', now(), now() + interval '9 s')
            """)
        )
        command.upgrade(config, "0003")
        runs = connection.execute(
            text("SELECT source_name, attempts, active_seconds FROM ingestion_runs ORDER BY id")
        ).all()
    assert runs == [("waiting", 0, 0), ("killed", 1, 0), ("done", 1, 9)]


def test_replacing_the_forecast_table_never_deletes_rows(engine: Engine) -> None:
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0005")
        connection.execute(
            text("""
            WITH model AS (INSERT INTO model_versions (purpose, name, version)
                           VALUES ('forecasting', 'other', '1') RETURNING id)
            INSERT INTO workload_forecasts (model_version_id, generated_at, target_date, predicted,
                                            lower, upper, coverage)
            SELECT id, now(), '2026-01-01', 2, 1, 3, 0.9 FROM model
            """)
        )
    with pytest.raises(ProgrammingError, match="contains rows"), engine.begin() as connection:
        command.upgrade(alembic_config(connection), "0006")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM workload_forecasts")) == 1


def test_foreign_keys_have_the_type_of_the_column_they_point_to(engine: Engine) -> None:
    """A narrower column would work until identifiers outgrow it."""
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "head")
        mismatches = connection.execute(
            text("""
            SELECT k.conname, a.attname FROM pg_constraint k
            CROSS JOIN LATERAL unnest(k.conkey, k.confkey) AS pair(here, there)
            JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = pair.here
            JOIN pg_attribute b ON b.attrelid = k.confrelid AND b.attnum = pair.there
            WHERE k.contype = 'f' AND a.atttypid <> b.atttypid
            """)
        ).all()
    assert mismatches == []


# The API's role. The password has characters that would break naive quoting.
API_USER, API_PASSWORD = "labflow_api_test", 'it\'s 100% "odd" @:/'


@pytest.fixture
def settings(url: URL) -> Iterator[MigrationSettings]:
    api = url.set(username=API_USER, password=API_PASSWORD)
    yield MigrationSettings.model_validate(
        {
            "migration_database_url": url.render_as_string(hide_password=False),
            "database_url": api.render_as_string(hide_password=False),
        }
    )
    # Roles belong to the whole server, so this one would outlive its database.
    owner = create_engine(url)
    with owner.begin() as connection:
        connection.execute(text(f"DROP OWNED BY {API_USER}"))
        connection.execute(text(f"DROP ROLE {API_USER}"))
    owner.dispose()


def test_api_role_can_work_with_rows_but_not_erase_them_or_change_tables(
    settings: MigrationSettings,
) -> None:
    migrate(settings)
    migrate(settings)  # Repeating a deployment must be harmless.

    api = create_engine(str(settings.database_url))
    with api.begin() as connection:
        connection.execute(text("INSERT INTO laboratories (code) VALUES ('LAB-01')"))
        connection.execute(text("UPDATE laboratories SET code = 'LAB-02'"))
        assert connection.scalar(text("SELECT code FROM laboratories")) == "LAB-02"
        assert connection.scalar(text("SELECT version_num FROM alembic_version"))
    for forbidden in (
        "DELETE FROM laboratories",
        "TRUNCATE laboratories CASCADE",
        "DROP TABLE unit_conversions",
        "ALTER TABLE laboratories ADD COLUMN x int",
        "CREATE TABLE x (id int)",
        "UPDATE alembic_version SET version_num = 'x'",
        "UPDATE daily_tests SET arrived = 0",
        "INSERT INTO instrument_days VALUES ('2026-01-01', 1, 0)",
        "CREATE ROLE x",
    ):
        with api.connect() as connection, pytest.raises(ProgrammingError) as error:
            connection.execute(text(forbidden))
        assert isinstance(error.value.orig, psycopg.errors.InsufficientPrivilege), forbidden
    api.dispose()


def test_a_failed_migration_changes_nothing(
    settings: MigrationSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr("app.migrate.grant_api_role", fail)
        with pytest.raises(RuntimeError, match="interrupted"):
            migrate(settings)
    with engine.connect() as connection:
        assert catalog(connection) == {}
    migrate(settings)  # Also creates the role that the fixture removes.


@pytest.mark.parametrize(
    ("changes", "message"),
    [({"password": None}, "needs a user and a password"), ({"username": "labflow"}, "must not")],
)
def test_unsafe_role_settings_are_refused(
    database_url: str, changes: dict[str, str | None], message: str
) -> None:
    owner = make_url(database_url).set(username="labflow")
    api = URL.create(
        **{**owner.translate_connect_args(), "drivername": owner.drivername, **changes}
    )
    settings = MigrationSettings.model_validate(
        {
            "migration_database_url": owner.render_as_string(hide_password=False),
            "database_url": api.render_as_string(hide_password=False),
        }
    )
    with pytest.raises(ValueError, match=message):
        migrate(settings)
