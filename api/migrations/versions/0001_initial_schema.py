"""initial schema."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_usage_rollups",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("surface", sa.String(length=16), nullable=True),
        sa.Column("tool", sa.String(length=64), nullable=True),
        sa.Column("command", sa.String(length=64), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("plott_version", sa.String(length=32), nullable=False),
        sa.Column("mcp_client", sa.String(length=32), nullable=True),
        sa.Column("os", sa.String(length=16), nullable=False),
        sa.Column("arch", sa.String(length=16), nullable=False),
        sa.Column("node_version", sa.String(length=16), nullable=False),
        sa.Column("ci", sa.Boolean(), nullable=False),
        sa.Column("event_count", sa.BigInteger(), nullable=False),
        sa.Column("unique_installs", sa.Integer(), nullable=False),
        sa.Column("unique_sessions", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "day",
            "event_type",
            "surface",
            "tool",
            "command",
            "ok",
            "error_code",
            "plott_version",
            "mcp_client",
            "os",
            "arch",
            "node_version",
            "ci",
            name="uq_daily_usage_rollups_dimensions",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        op.f("ix_daily_usage_rollups_day"), "daily_usage_rollups", ["day"], unique=False
    )
    op.create_table(
        "ingest_rejections",
        sa.Column("received_hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("received_hour", "reason"),
    )
    op.create_table(
        "raw_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("received_hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("schema_version", sa.SmallInteger(), nullable=False),
        sa.Column("install_id", sa.String(length=64), nullable=False),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("surface", sa.String(length=16), nullable=True),
        sa.Column("tool", sa.String(length=64), nullable=True),
        sa.Column("command", sa.String(length=64), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("count", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("plott_version", sa.String(length=32), nullable=False),
        sa.Column("node_version", sa.String(length=16), nullable=False),
        sa.Column("os", sa.String(length=16), nullable=False),
        sa.Column("arch", sa.String(length=16), nullable=False),
        sa.Column("ci", sa.Boolean(), nullable=False),
        sa.Column("mcp_client", sa.String(length=32), nullable=True),
        sa.Column("mcp_client_version", sa.String(length=16), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_raw_events_received_hour_event_type",
        "raw_events",
        ["received_hour", "event_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("raw_events")
    op.drop_table("ingest_rejections")
    op.drop_table("daily_usage_rollups")
