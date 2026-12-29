"""anomaly detection"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

OLD_CATEGORIES = (
    "'turnaround_time', 'failure_rate', 'workload', 'performance_degradation',"
    " 'measurement_shift', 'queue_length', 'rejection_rate'"
)


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, condition)


def _replace_finding(moment: str) -> None:
    name = "uq_detected_anomalies_finding"
    place = ("laboratory_id", "department_id", "instrument_id")
    op.drop_constraint(name, "detected_anomalies", type_="unique")
    op.create_unique_constraint(
        name,
        "detected_anomalies",
        ["model_version_id", "category", *place, moment],
        postgresql_nulls_not_distinct=True,
    )


def upgrade() -> None:
    # Two findings may look back to the same hour, but they are never made at the same one.
    _replace_finding("detected_at")
    _replace_check(
        "detected_anomalies",
        "category_known",
        f"category IN ({OLD_CATEGORIES}, 'instrument_outage')",
    )
    moment = sa.DateTime(timezone=True)
    op.add_column("detected_anomalies", sa.Column("resolved_at", moment, nullable=True))
    op.create_check_constraint(
        "resolved_after_detection", "detected_anomalies", "resolved_at > detected_at"
    )
    op.add_column("model_versions", sa.Column("last_run_at", moment, nullable=True))
    op.add_column("model_versions", sa.Column("checked_until", moment, nullable=True))
    # A method that follows the most recent weeks has no training period.
    op.alter_column("model_versions", "trained_from", nullable=True)
    op.alter_column("model_versions", "trained_to", nullable=True)
    _replace_check(
        "model_versions",
        "training_window_ordered",
        "trained_from < trained_to AND num_nulls(trained_from, trained_to) <> 1",
    )


def downgrade() -> None:
    _replace_finding("window_start")
    # Fails if outages or methods without a training period are stored: the old schema has no
    # place for them, and dropping them silently would lose data.
    _replace_check("model_versions", "training_window_ordered", "trained_from < trained_to")
    op.alter_column("model_versions", "trained_to", nullable=False)
    op.alter_column("model_versions", "trained_from", nullable=False)
    op.drop_column("model_versions", "checked_until")
    op.drop_column("model_versions", "last_run_at")
    op.drop_constraint("resolved_after_detection", "detected_anomalies", type_="check")
    op.drop_column("detected_anomalies", "resolved_at")
    _replace_check("detected_anomalies", "category_known", f"category IN ({OLD_CATEGORIES})")
