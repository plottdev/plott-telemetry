"""bytewise id collation."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ID_COLUMNS = ("install_id", "session_id")


def upgrade() -> None:
    # Hex IDs need no locale rules, and bytewise comparison speeds up distinct counts.
    for column in ID_COLUMNS:
        op.alter_column("raw_events", column, type_=sa.String(64, collation="C"))


def downgrade() -> None:
    for column in ID_COLUMNS:
        op.alter_column("raw_events", column, type_=sa.String(64, collation="default"))
