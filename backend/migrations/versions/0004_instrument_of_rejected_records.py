"""instrument of rejected records"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rows rejected earlier keep NULL, which the API reports as "unattributed". Reading the
    # instrument from their text would mean parsing three source formats in SQL. Ingesting a
    # file again with --again fills it in.
    op.add_column("rejected_records", sa.Column("instrument_id", sa.SmallInteger(), nullable=True))
    op.create_foreign_key(
        "fk_rejected_records_instrument_id",
        "rejected_records",
        "instruments",
        ["instrument_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_rejected_records_instrument_id", "rejected_records", type_="foreignkey")
    op.drop_column("rejected_records", "instrument_id")
