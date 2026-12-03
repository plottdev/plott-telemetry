from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RawEvent(Base):
    __tablename__ = "raw_events"
    __table_args__ = (
        Index("ix_raw_events_received_hour_event_type", "received_hour", "event_type"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    received_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    schema_version: Mapped[int] = mapped_column(SmallInteger)
    # Bytewise collation keeps distinct counts over hex IDs fast.
    install_id: Mapped[str] = mapped_column(String(64, collation="C"))
    session_id: Mapped[str] = mapped_column(String(64, collation="C"))
    event_type: Mapped[str] = mapped_column(String(32))
    surface: Mapped[str | None] = mapped_column(String(16))
    tool: Mapped[str | None] = mapped_column(String(64))
    command: Mapped[str | None] = mapped_column(String(64))
    ok: Mapped[bool | None]
    # Holds the tool error for mcp.tool and the end reason for session.end.
    error_code: Mapped[str | None] = mapped_column(String(64))
    count: Mapped[int] = mapped_column(server_default=text("1"))
    plott_version: Mapped[str] = mapped_column(String(32))
    node_version: Mapped[str] = mapped_column(String(16))
    os: Mapped[str] = mapped_column(String(16))
    arch: Mapped[str] = mapped_column(String(16))
    ci: Mapped[bool]
    mcp_client: Mapped[str | None] = mapped_column(String(32))
    mcp_client_version: Mapped[str | None] = mapped_column(String(16))


class IngestBatch(Base):
    """One row per delivered batch, so a client re-send stores nothing twice."""

    __tablename__ = "ingest_batches"

    batch_id: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64, collation="C"))
    seq: Mapped[int | None]
    age_hours: Mapped[int | None] = mapped_column(SmallInteger)
    received_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class IngestRejection(Base):
    __tablename__ = "ingest_rejections"

    received_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    reason: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int]


class DailyUsageRollup(Base):
    __tablename__ = "daily_usage_rollups"
    __table_args__ = (
        UniqueConstraint(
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

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    event_type: Mapped[str] = mapped_column(String(32))
    surface: Mapped[str | None] = mapped_column(String(16))
    tool: Mapped[str | None] = mapped_column(String(64))
    command: Mapped[str | None] = mapped_column(String(64))
    ok: Mapped[bool | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    plott_version: Mapped[str] = mapped_column(String(32))
    mcp_client: Mapped[str | None] = mapped_column(String(32))
    os: Mapped[str] = mapped_column(String(16))
    arch: Mapped[str] = mapped_column(String(16))
    node_version: Mapped[str] = mapped_column(String(16))
    ci: Mapped[bool]
    event_count: Mapped[int] = mapped_column(BigInteger)
    unique_installs: Mapped[int]
    unique_sessions: Mapped[int]


class ActiveRollup(Base):
    """Distinct installs and sessions per UTC day or month.

    Distinct counts in daily_usage_rollups cannot be summed across dimensions or days.
    """

    __tablename__ = "active_rollups"

    period: Mapped[str] = mapped_column(String(8), primary_key=True)
    period_start: Mapped[date] = mapped_column(Date, primary_key=True)
    unique_installs: Mapped[int]
    unique_sessions: Mapped[int]
