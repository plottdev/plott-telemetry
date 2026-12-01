from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics import utc_day, utc_today
from plott_telemetry.db.models import DailyUsageRollup, RawEvent


@dataclass(frozen=True)
class RollupSummary:
    days_processed: int
    rollup_rows_written: int
    raw_rows_purged: int


async def run_rollup(
    session: AsyncSession, *, now: datetime | None = None, purge_raw: bool = True
) -> RollupSummary:
    """Roll up and purge in the caller's transaction."""
    today = utc_today(now)
    day = utc_day(RawEvent.received_hour)
    dimensions = (
        RawEvent.event_type,
        RawEvent.surface,
        RawEvent.tool,
        RawEvent.command,
        RawEvent.ok,
        RawEvent.error_code,
        RawEvent.plott_version,
        RawEvent.mcp_client,
        RawEvent.os,
        RawEvent.arch,
        RawEvent.node_version,
        RawEvent.ci,
    )
    # shortcut: schedule well after 00:00 UTC, reprocess rolled-up days if late commits are missed.
    rolled_up = select(1).where(DailyUsageRollup.day == day).exists()
    groups = (
        select(
            day,
            *dimensions,
            func.sum(RawEvent.count),
            func.count(RawEvent.install_id.distinct()),
            func.count(RawEvent.session_id.distinct()),
        )
        .where(day < today, ~rolled_up)
        .group_by(day, *dimensions)
        # Keep conflict acquisition in the same order when jobs overlap.
        .order_by(day, *dimensions)
    )
    written = (
        insert(DailyUsageRollup)
        .from_select(
            [
                "day",
                *(column.key for column in dimensions),
                "event_count",
                "unique_installs",
                "unique_sessions",
            ],
            groups,
        )
        .on_conflict_do_nothing(constraint="uq_daily_usage_rollups_dimensions")
        .returning(DailyUsageRollup.day)
        .cte("written")
    )
    result = await session.execute(select(func.count(written.c.day.distinct()), func.count()))
    days_processed, rows_written = result.one()

    rows_purged = 0
    if purge_raw:
        cutoff = datetime.combine(today - timedelta(days=365), time.min, UTC)
        deleted = (
            delete(RawEvent)
            .where(RawEvent.received_hour < cutoff)
            .returning(RawEvent.id)
            .cte("deleted")
        )
        rows_purged = (
            await session.execute(select(func.count()).select_from(deleted))
        ).scalar_one()

    return RollupSummary(days_processed, rows_written, rows_purged)
