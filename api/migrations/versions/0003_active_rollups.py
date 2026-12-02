"""active rollups."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "active_rollups",
        sa.Column("period", sa.String(length=8), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("unique_installs", sa.Integer(), nullable=False),
        sa.Column("unique_sessions", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("period", "period_start"),
    )


def downgrade() -> None:
    op.drop_table("active_rollups")
