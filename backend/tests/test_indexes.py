"""Every index answers a named query, and PostgreSQL is able to use it for that query."""

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from alembic import command
from named_queries import INDEXES, QUERIES, WITHOUT_INDEX
from sqlalchemy import Connection, create_engine, text

from app.migrate import alembic_config

pytestmark = pytest.mark.integration

VALUES = {
    "laboratory": 1,
    "department": 1,
    "instrument": 1,
    "sample": 1,
    "since": datetime(2026, 3, 1, tzinfo=UTC),
    "until": datetime(2026, 3, 31, tzinfo=UTC),
}


@pytest.fixture(scope="module")
def db(database_url: str) -> Iterator[Connection]:
    engine = create_engine(database_url)
    with engine.begin() as connection:
        command.upgrade(alembic_config(connection), "head")
        yield connection
    engine.dispose()


def test_every_index_is_tied_to_a_named_query(db: Connection) -> None:
    existing = db.scalars(
        text("""
        SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
        WHERE c.relnamespace = 'public'::regnamespace
          AND NOT EXISTS (SELECT FROM pg_constraint WHERE conindid = i.indexrelid)
        """)
    )
    assert set(existing) == set(INDEXES)
    served = {query for queries in INDEXES.values() for query in queries}
    assert served | set(WITHOUT_INDEX) == set(QUERIES)


@pytest.mark.parametrize(
    ("index", "query"), [(index, query) for index, queries in INDEXES.items() for query in queries]
)
def test_the_planner_can_use_the_index(db: Connection, index: str, query: str) -> None:
    """The tables are empty here, so scanning them is ruled out to see the alternative."""
    db.execute(text("SET LOCAL enable_seqscan = off"))
    sql = QUERIES[query]
    used = {name: value for name, value in VALUES.items() if f":{name}" in sql}
    plan = "\n".join(db.scalars(text(f"EXPLAIN {sql}"), used))
    assert index in plan


@pytest.mark.parametrize("query", QUERIES)
def test_named_queries_run(db: Connection, query: str) -> None:
    sql = QUERIES[query]
    used = {name: value for name, value in VALUES.items() if f":{name}" in sql}
    assert db.execute(text(sql), used).all() == []
