"""analytical indexes"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_test_results_open",
        "test_results",
        ["laboratory_id", "department_id"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued', 'in_progress')"),
    )
    op.create_index("ix_test_results_sample", "test_results", ["sample_id"], unique=False)
    op.create_index(
        "ix_test_results_times",
        "test_results",
        ["arrived_at", "completed_at"],
        unique=False,
        postgresql_using="brin",
        postgresql_with={"pages_per_range": 32, "autosummarize": True},
    )


def downgrade() -> None:
    op.drop_index(
        "ix_test_results_times",
        table_name="test_results",
        postgresql_using="brin",
        postgresql_with={"pages_per_range": 32, "autosummarize": True},
    )
    op.drop_index("ix_test_results_sample", table_name="test_results")
    op.drop_index(
        "ix_test_results_open",
        table_name="test_results",
        postgresql_where=sa.text("status IN ('queued', 'in_progress')"),
    )
