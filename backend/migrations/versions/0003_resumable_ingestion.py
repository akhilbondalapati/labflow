"""resumable ingestion"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ingestion_runs",
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "ingestion_runs",
        sa.Column("active_seconds", sa.Double(), server_default=sa.text("0"), nullable=False),
    )
    # Until now a run had one attempt and worked from its start to its end.
    op.execute(
        """UPDATE ingestion_runs SET attempts = 1,
               active_seconds = coalesce(extract(epoch FROM finished_at - started_at), 0)
           WHERE started_at IS NOT NULL"""
    )
    op.create_check_constraint(
        "effort_not_negative", "ingestion_runs", "least(attempts, active_seconds) >= 0"
    )


def downgrade() -> None:
    op.drop_constraint("effort_not_negative", "ingestion_runs", type_="check")
    op.drop_column("ingestion_runs", "active_seconds")
    op.drop_column("ingestion_runs", "attempts")
