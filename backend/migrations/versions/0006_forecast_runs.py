"""forecast runs"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _drop_if_empty(table: str) -> None:
    """The two versions of the table hold different facts, so rows cannot be moved. No release
    ever wrote to the old one. If there are rows anyway, stop instead of losing them."""
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM {table}) THEN
                RAISE EXCEPTION '{table} contains rows, which this migration would delete';
            END IF;
        END $$
    """)
    op.drop_table(table)


def upgrade() -> None:
    _drop_if_empty("workload_forecasts")
    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("trained_from", sa.Date(), nullable=False),
        sa.Column("trained_to", sa.Date(), nullable=False),
        sa.Column("coverage", sa.Double(), nullable=False),
        sa.Column("input_sha256", sa.Text(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(
            "trained_from <= trained_to", name=op.f("ck_forecast_runs_training_window_ordered")
        ),
        sa.CheckConstraint(
            "coverage > 0 AND coverage < 1", name=op.f("ck_forecast_runs_coverage_is_a_fraction")
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_forecast_runs_model_version_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecast_runs")),
    )
    op.create_table(
        "forecast_series",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("measure", sa.Text(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=True),
        sa.Column("department_id", sa.SmallInteger(), nullable=True),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("test_category", sa.Text(), nullable=True),
        sa.Column("history_days", sa.Integer(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.CheckConstraint(
            "measure IN ('tests', 'samples')", name=op.f("ck_forecast_series_measure_known")
        ),
        sa.CheckConstraint(
            "instrument_id IS NULL OR num_nulls(laboratory_id, department_id) = 0",
            name=op.f("ck_forecast_series_instrument_has_a_place"),
        ),
        sa.CheckConstraint(
            "history_days >= 0", name=op.f("ck_forecast_series_history_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["forecast_runs.id"], name=op.f("fk_forecast_series_run_id")
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_forecast_series_laboratory_id")
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_forecast_series_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id", "laboratory_id", "department_id"],
            ["instruments.id", "instruments.laboratory_id", "instruments.department_id"],
            name="fk_forecast_series_instrument",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecast_series")),
        sa.UniqueConstraint(
            "run_id",
            "measure",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "test_category",
            name="uq_forecast_series_scope",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_table(
        "workload_forecasts",
        sa.Column("series_id", sa.BigInteger(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("predicted", sa.Double(), nullable=False),
        sa.Column("lower", sa.Double(), nullable=False),
        sa.Column("upper", sa.Double(), nullable=False),
        sa.CheckConstraint(
            "0 <= lower AND lower <= predicted AND predicted <= upper AND upper < 'Infinity'",
            name=op.f("ck_workload_forecasts_interval_ordered"),
        ),
        sa.ForeignKeyConstraint(
            ["series_id"], ["forecast_series.id"], name=op.f("fk_workload_forecasts_series_id")
        ),
        sa.PrimaryKeyConstraint("series_id", "target_date", name=op.f("pk_workload_forecasts")),
    )


def downgrade() -> None:
    for table in ("workload_forecasts", "forecast_series", "forecast_runs"):
        _drop_if_empty(table)
    op.create_table(
        "workload_forecasts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("model_version_id", sa.Integer(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.Column("laboratory_id", sa.SmallInteger(), nullable=True),
        sa.Column("department_id", sa.SmallInteger(), nullable=True),
        sa.Column("instrument_id", sa.SmallInteger(), nullable=True),
        sa.Column("test_category", sa.Text(), nullable=True),
        sa.Column("predicted", sa.Double(), nullable=False),
        sa.Column("lower", sa.Double(), nullable=False),
        sa.Column("upper", sa.Double(), nullable=False),
        sa.Column("coverage", sa.Double(), nullable=False),
        sa.CheckConstraint(
            "0 <= lower AND lower <= predicted AND predicted <= upper AND upper < 'Infinity'",
            name=op.f("ck_workload_forecasts_interval_ordered"),
        ),
        sa.CheckConstraint(
            "coverage > 0 AND coverage < 1",
            name=op.f("ck_workload_forecasts_coverage_is_a_fraction"),
        ),
        sa.ForeignKeyConstraint(
            ["department_id"], ["departments.id"], name=op.f("fk_workload_forecasts_department_id")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"], ["instruments.id"], name=op.f("fk_workload_forecasts_instrument_id")
        ),
        sa.ForeignKeyConstraint(
            ["laboratory_id"], ["laboratories.id"], name=op.f("fk_workload_forecasts_laboratory_id")
        ),
        sa.ForeignKeyConstraint(
            ["model_version_id"],
            ["model_versions.id"],
            name=op.f("fk_workload_forecasts_model_version_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workload_forecasts")),
        sa.UniqueConstraint(
            "generated_at",
            "model_version_id",
            "laboratory_id",
            "department_id",
            "instrument_id",
            "test_category",
            "target_date",
            name="uq_workload_forecasts_target",
            postgresql_nulls_not_distinct=True,
        ),
    )
