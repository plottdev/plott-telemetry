"""ingest batches."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ingest_batches",
        sa.Column("batch_id", sa.String(length=64, collation="C"), nullable=False),
        sa.Column("session_id", sa.String(length=64, collation="C"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=True),
        sa.Column("age_hours", sa.SmallInteger(), nullable=True),
        sa.Column("received_hour", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("batch_id"),
    )
    op.create_index(
        op.f("ix_ingest_batches_received_hour"), "ingest_batches", ["received_hour"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_ingest_batches_received_hour"), table_name="ingest_batches")
    op.drop_table("ingest_batches")
