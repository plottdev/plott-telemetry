from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import ColumnElement, delete, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics import utc_day, utc_month, utc_today
from plott_telemetry.db.models import ActiveRollup, DailyUsageRollup, IngestBatch, RawEvent


@dataclass(frozen=True)
class RollupSummary:
    days_processed: int
    rollup_rows_written: int
    raw_rows_purged: int


async def _roll_up_actives(
    session: AsyncSession, period: str, start: ColumnElement[date], before: date
) -> None:
    rolled_up = (
        select(1).where(ActiveRollup.period == period, ActiveRollup.period_start == start).exists()
    )
    counts = (
        select(
            literal(period),
            start,
            func.count(RawEvent.install_id.distinct()),
            func.count(RawEvent.session_id.distinct()),
        )
        .where(start < before, ~rolled_up)
        .group_by(start)
        # Keep conflict acquisition in the same order when jobs overlap.
        .order_by(start)
    )
    await session.execute(
        insert(ActiveRollup)
        .from_select(["period", "period_start", "unique_installs", "unique_sessions"], counts)
        .on_conflict_do_nothing()
    )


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

    # Only completed periods are written, so a month appears once the next one starts.
    await _roll_up_actives(session, "day", day, today)
    await _roll_up_actives(
        session, "month", utc_month(RawEvent.received_hour), today.replace(day=1)
    )

    rows_purged = 0
    if purge_raw:
        cutoff = datetime.combine(today - timedelta(days=365), time.min, UTC)
        await session.execute(delete(IngestBatch).where(IngestBatch.received_hour < cutoff))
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
