"""uploads and the series behind an alert"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

NAME = "times_match_status"
FINISHED = "(status IN ('succeeded', 'failed')) = (finished_at IS NOT NULL)"


def upgrade() -> None:
    op.add_column("detected_anomalies", sa.Column("series", postgresql.JSONB(), nullable=True))
    op.drop_constraint(NAME, "ingestion_runs", type_="check")
    op.create_check_constraint(
        NAME, "ingestion_runs", f"(status = 'pending' OR started_at IS NOT NULL) AND {FINISHED}"
    )


def downgrade() -> None:
    # Fails if a run that had started before is waiting again. The old rule cannot express that.
    op.drop_constraint(NAME, "ingestion_runs", type_="check")
    op.create_check_constraint(
        NAME, "ingestion_runs", f"(status = 'pending') = (started_at IS NULL) AND {FINISHED}"
    )
    op.drop_column("detected_anomalies", "series")
