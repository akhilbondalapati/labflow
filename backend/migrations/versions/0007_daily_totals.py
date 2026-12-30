"""daily totals"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# What each result adds to the days it arrived and ended on. {rows} is a table with results.
COUNTED = """
    SELECT day, laboratory_id, department_id, test_definition_id, instrument_id,
           sum(arrived) AS arrived, sum(completed) AS completed, sum(failed) AS failed
    FROM (
        SELECT (arrived_at AT TIME ZONE 'UTC')::date AS day, laboratory_id, department_id,
               test_definition_id, instrument_id, 1 AS arrived, 0 AS completed, 0 AS failed
        FROM {rows}
        UNION ALL
        SELECT (completed_at AT TIME ZONE 'UTC')::date, laboratory_id, department_id,
               test_definition_id, instrument_id, 0,
               (status = 'completed')::int, (status = 'failed')::int
        FROM {rows} WHERE completed_at IS NOT NULL
    ) AS moments
    GROUP BY 1, 2, 3, 4, 5
"""

ADD = f"""
    INSERT INTO daily_tests AS known
        (day, laboratory_id, department_id, test_definition_id, instrument_id,
         arrived, completed, failed)
    {COUNTED.format(rows="new_rows")}
    ON CONFLICT ON CONSTRAINT uq_daily_tests_place DO UPDATE
    SET arrived = known.arrived + excluded.arrived,
        completed = known.completed + excluded.completed,
        failed = known.failed + excluded.failed;
"""

SUBTRACT = f"""
    UPDATE daily_tests AS known
    SET arrived = known.arrived - gone.arrived,
        completed = known.completed - gone.completed,
        failed = known.failed - gone.failed
    FROM ({COUNTED.format(rows="old_rows")}) AS gone
    WHERE (known.day, known.laboratory_id, known.department_id, known.test_definition_id)
        = (gone.day, gone.laboratory_id, gone.department_id, gone.test_definition_id)
      AND known.instrument_id IS NOT DISTINCT FROM gone.instrument_id;
"""

# A run lasts at most a day, so it touches the day it started and perhaps the next one.
TOUCHED = """
    SELECT instrument_id, (started_at AT TIME ZONE 'UTC')::date AS day FROM {rows}
    WHERE completed_at IS NOT NULL
    UNION
    SELECT instrument_id, (completed_at AT TIME ZONE 'UTC')::date FROM {rows}
    WHERE completed_at IS NOT NULL
"""

# Runs overlap, so their durations cannot be added up. The days are calculated again from all
# their runs. {runs} limits what has to be read.
BUSY = """
    INSERT INTO instrument_days (day, instrument_id, busy_seconds)
    SELECT touched.day, touched.instrument_id,
           coalesce((SELECT sum(date_part('epoch', upper(part) - lower(part)))
                     FROM unnest(range_agg(runs.run)) AS part), 0)
    FROM ({touched}) AS touched
    LEFT JOIN (
        SELECT instrument_id, day,
               tstzrange(greatest(started_at, day::timestamp AT TIME ZONE 'UTC'),
                         least(completed_at, (day + 1)::timestamp AT TIME ZONE 'UTC')) AS run
        FROM (
            SELECT instrument_id, started_at, completed_at,
                   (started_at AT TIME ZONE 'UTC')::date AS day
            FROM test_results WHERE {runs}
            UNION ALL
            SELECT instrument_id, started_at, completed_at,
                   (completed_at AT TIME ZONE 'UTC')::date
            FROM test_results
            WHERE {runs} AND (completed_at AT TIME ZONE 'UTC')::date
                          <> (started_at AT TIME ZONE 'UTC')::date
        ) AS by_day
    ) AS runs USING (instrument_id, day)
    GROUP BY 1, 2
    ON CONFLICT (day, instrument_id) DO UPDATE SET busy_seconds = excluded.busy_seconds;
"""

# arrived_at follows from the other two. It is there for the BRIN index.
NEARBY = """completed_at >= first_day::timestamp AT TIME ZONE 'UTC'
            AND started_at < (last_day + 1)::timestamp AT TIME ZONE 'UTC'
            AND arrived_at < (last_day + 1)::timestamp AT TIME ZONE 'UTC'"""


def _function(name: str, declare: str, body: str) -> None:
    # SECURITY DEFINER: the API's role may not write to the totals, except through here.
    # The plan depends on how many rows a batch has and how far apart they are.
    op.execute(f"""
        CREATE FUNCTION {name}() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp SET plan_cache_mode = force_custom_plan
        AS $$ {declare} BEGIN {body} RETURN NULL; END $$
    """)


def _busy(rows: str) -> str:
    touched = " UNION ".join(TOUCHED.format(rows=name) for name in rows.split())
    return f"""
        SELECT min(day), max(day) INTO first_day, last_day FROM ({touched}) AS touched;
        IF first_day IS NOT NULL THEN {BUSY.format(touched=touched, runs=NEARBY)} END IF;
    """


def upgrade() -> None:
    op.create_table(
        "daily_tests",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=False),
        sa.Column("department_id", sa.SmallInteger(), nullable=False),
        sa.Column("test_definition_id", sa.SmallInteger(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("arrived", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "least(arrived, completed, failed) >= 0",
            name=op.f("ck_daily_tests_counts_not_negative"),
        ),
        sa.UniqueConstraint(
            "day",
            "laboratory_id",
            "department_id",
            "test_definition_id",
            "instrument_id",
            name="uq_daily_tests_place",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "instrument_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=False),
        sa.Column("busy_seconds", sa.Double(), nullable=False),
        sa.CheckConstraint(
            "busy_seconds BETWEEN 0 AND 86400", name=op.f("ck_instrument_days_fits_into_a_day")
        ),
        sa.PrimaryKeyConstraint("day", "instrument_id", name=op.f("pk_instrument_days")),
    )

    days = "DECLARE first_day date; last_day date;"
    _function("totals_after_insert", days, ADD + _busy("new_rows"))
    _function("totals_after_update", days, SUBTRACT + ADD + _busy("old_rows new_rows"))
    _function("totals_after_delete", days, SUBTRACT + _busy("old_rows"))
    _function("totals_after_truncate", "", "DELETE FROM daily_tests; DELETE FROM instrument_days;")
    for event, transition in (
        ("insert", "REFERENCING NEW TABLE AS new_rows"),
        ("update", "REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows"),
        ("delete", "REFERENCING OLD TABLE AS old_rows"),
        ("truncate", ""),
    ):
        # Creating a trigger keeps others from writing until this transaction ends, so no result
        # can slip in between the triggers and the totals of what is stored already.
        op.execute(f"""
            CREATE TRIGGER totals_after_{event} AFTER {event.upper()} ON test_results {transition}
            FOR EACH STATEMENT EXECUTE FUNCTION totals_after_{event}()
        """)
    op.execute(f"INSERT INTO daily_tests {COUNTED.format(rows='test_results')} ORDER BY day")
    op.execute(
        BUSY.format(touched=TOUCHED.format(rows="test_results"), runs="completed_at IS NOT NULL")
    )


def downgrade() -> None:
    for event in ("insert", "update", "delete", "truncate"):
        op.execute(f"DROP TRIGGER totals_after_{event} ON test_results")
        op.execute(f"DROP FUNCTION totals_after_{event}()")
    op.drop_table("instrument_days")
    op.drop_table("daily_tests")
