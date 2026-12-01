from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby

from pydantic import BaseModel
from sqlalchemy import SQLColumnExpression, String, func, literal, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics import utc_day, utc_today
from plott_telemetry.db.models import IngestRejection, RawEvent


class UsageTotals(BaseModel):
    active_installs: int = 0
    sessions: int = 0
    mcp_tool_calls: int = 0
    mcp_error_calls: int = 0
    mcp_error_rate: float = 0.0
    cli_commands: int = 0


class DailyUsage(BaseModel):
    day: date
    active_installs: int = 0
    sessions: int = 0
    mcp_calls: int = 0
    mcp_errors: int = 0
    cli_commands: int = 0


class Overview(BaseModel):
    current: UsageTotals
    previous: UsageTotals
    daily: list[DailyUsage]


class ToolError(BaseModel):
    error_code: str
    count: int


class McpToolUsage(BaseModel):
    tool: str
    total_calls: int
    ok_calls: int
    error_calls: int
    error_rate: float
    errors: list[ToolError]


class CliCommandUsage(BaseModel):
    command: str
    total_runs: int
    ok_runs: int
    error_runs: int
    success_rate: float


class EnvironmentBucket[T: (str, bool)](BaseModel):
    value: T
    unique_installs: int
    event_count: int


class Environment(BaseModel):
    plott_versions: list[EnvironmentBucket[str]]
    mcp_clients: list[EnvironmentBucket[str]]
    os: list[EnvironmentBucket[str]]
    arch: list[EnvironmentBucket[str]]
    node_versions: list[EnvironmentBucket[str]]
    ci: list[EnvironmentBucket[bool]]


class RejectionCount(BaseModel):
    reason: str
    count: int


class DailyIngest(BaseModel):
    day: date
    accepted: int
    rejected: int


class IngestHealth(BaseModel):
    accepted_events: int
    rejected_events: int
    rejection_rate: float
    reasons: list[RejectionCount]
    daily: list[DailyIngest]


def _window(days: int, now: datetime | None) -> tuple[datetime, datetime]:
    if not 1 <= days <= 180:
        raise ValueError("days must be between 1 and 180")
    today = utc_today(now)
    return (
        datetime.combine(today - timedelta(days=days - 1), time.min, UTC),
        datetime.combine(today + timedelta(days=1), time.min, UTC),
    )


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


async def query_overview(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> Overview:
    start, end = _window(days, now)
    start_day = start.date()
    raw_day = utc_day(RawEvent.received_hour)
    events = (
        select(
            raw_day.label("day"),
            RawEvent.install_id,
            RawEvent.session_id,
            RawEvent.event_type,
            RawEvent.ok,
            RawEvent.count,
        )
        .where(RawEvent.received_hour >= start - timedelta(days=days), RawEvent.received_hour < end)
        .subquery()
    )
    day = events.c.day
    current = day >= start_day
    mcp = events.c.event_type == "mcp.tool"
    rows = await session.execute(
        select(
            current,
            day,
            func.count(events.c.install_id.distinct()),
            func.count(events.c.session_id.distinct()),
            func.coalesce(func.sum(events.c.count).filter(mcp), 0),
            func.coalesce(func.sum(events.c.count).filter(mcp, events.c.ok.is_(False)), 0),
            func.coalesce(func.sum(events.c.count).filter(events.c.event_type == "cli.command"), 0),
        ).group_by(func.grouping_sets(tuple_(current), tuple_(current, day)))
    )
    totals = {True: UsageTotals(), False: UsageTotals()}
    daily: dict[date, DailyUsage] = {}
    for is_current, bucket, installs, sessions, mcp_calls, errors, commands in rows:
        if bucket is None:
            totals[is_current] = UsageTotals(
                active_installs=installs,
                sessions=sessions,
                mcp_tool_calls=mcp_calls,
                mcp_error_calls=errors,
                mcp_error_rate=_rate(errors, mcp_calls),
                cli_commands=commands,
            )
        elif is_current:
            daily[bucket] = DailyUsage(
                day=bucket,
                active_installs=installs,
                sessions=sessions,
                mcp_calls=mcp_calls,
                mcp_errors=errors,
                cli_commands=commands,
            )
    return Overview(
        current=totals[True],
        previous=totals[False],
        daily=[
            daily.get(day, DailyUsage(day=day))
            for day in (start_day + timedelta(days=offset) for offset in range(days))
        ],
    )


async def query_mcp_tools(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> list[McpToolUsage]:
    start, end = _window(days, now)
    event = RawEvent
    count = func.sum(event.count)
    rows = await session.execute(
        select(event.tool, event.ok, event.error_code, count)
        .where(
            event.received_hour >= start,
            event.received_hour < end,
            event.event_type == "mcp.tool",
            event.tool.is_not(None),
        )
        .group_by(event.tool, event.ok, event.error_code)
        .order_by(event.tool, count.desc(), event.error_code)
    )
    tools = []
    for tool, buckets in groupby(rows, key=lambda row: row[0]):
        ok_calls = 0
        error_calls = 0
        total = 0
        errors = []
        for _, ok, error_code, calls in buckets:
            total += calls
            if ok is True:
                ok_calls += calls
            elif ok is False:
                error_calls += calls
                if error_code is not None:
                    errors.append(ToolError(error_code=error_code, count=calls))
        tools.append(
            McpToolUsage(
                tool=tool,
                total_calls=total,
                ok_calls=ok_calls,
                error_calls=error_calls,
                error_rate=_rate(error_calls, total),
                errors=errors,
            )
        )
    return sorted(tools, key=lambda tool: -tool.total_calls)


async def query_cli_commands(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> list[CliCommandUsage]:
    start, end = _window(days, now)
    event = RawEvent
    total = func.sum(event.count)
    rows = await session.execute(
        select(
            event.command,
            total,
            func.coalesce(func.sum(event.count).filter(event.ok.is_(True)), 0),
            func.coalesce(func.sum(event.count).filter(event.ok.is_(False)), 0),
        )
        .where(
            event.received_hour >= start,
            event.received_hour < end,
            event.event_type == "cli.command",
            event.command.is_not(None),
        )
        .group_by(event.command)
        .order_by(total.desc(), event.command)
    )
    return [
        CliCommandUsage(
            command=command,
            total_runs=runs,
            ok_runs=ok,
            error_runs=errors,
            success_rate=_rate(ok, runs),
        )
        for command, runs, ok, errors in rows
    ]


async def _environment_buckets[T: (str, bool)](
    session: AsyncSession, column: SQLColumnExpression[T | None], start: datetime, end: datetime
) -> list[EnvironmentBucket[T]]:
    installs = func.count(RawEvent.install_id.distinct())
    rows = await session.execute(
        select(column, installs, func.sum(RawEvent.count))
        .where(RawEvent.received_hour >= start, RawEvent.received_hour < end, column.is_not(None))
        .group_by(column)
        .order_by(installs.desc(), column)
    )
    return [
        EnvironmentBucket(value=value, unique_installs=installs, event_count=events)
        for value, installs, events in rows
        if value is not None
    ]


async def query_environment(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> Environment:
    start, end = _window(days, now)
    return Environment(
        plott_versions=await _environment_buckets(session, RawEvent.plott_version, start, end),
        mcp_clients=await _environment_buckets(session, RawEvent.mcp_client, start, end),
        os=await _environment_buckets(session, RawEvent.os, start, end),
        arch=await _environment_buckets(session, RawEvent.arch, start, end),
        node_versions=await _environment_buckets(session, RawEvent.node_version, start, end),
        ci=await _environment_buckets(session, RawEvent.ci, start, end),
    )


async def query_ingest_health(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> IngestHealth:
    start, end = _window(days, now)
    start_day = start.date()
    raw_day = utc_day(RawEvent.received_hour)
    rejected_day = utc_day(IngestRejection.received_hour)
    # An aggregated MCP row is one accepted envelope entry, the unit counted at ingestion.
    accepted = (
        select(raw_day, literal(None, String), func.count())
        .where(RawEvent.received_hour >= start, RawEvent.received_hour < end)
        .group_by(raw_day)
    )
    rejected = (
        select(rejected_day, IngestRejection.reason, func.sum(IngestRejection.count))
        .where(IngestRejection.received_hour >= start, IngestRejection.received_hour < end)
        .group_by(rejected_day, IngestRejection.reason)
    )
    accepted_by_day: Counter[date] = Counter()
    rejected_by_day: Counter[date] = Counter()
    reasons: Counter[str] = Counter()
    for day, reason, count in await session.execute(accepted.union_all(rejected)):
        if reason is None:
            accepted_by_day[day] = count
        else:
            rejected_by_day[day] += count
            reasons[reason] += count

    accepted_total = accepted_by_day.total()
    rejected_total = rejected_by_day.total()
    return IngestHealth(
        accepted_events=accepted_total,
        rejected_events=rejected_total,
        rejection_rate=_rate(rejected_total, accepted_total + rejected_total),
        reasons=[
            RejectionCount(reason=reason, count=count)
            for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
        ],
        daily=[
            DailyIngest(day=day, accepted=accepted_by_day[day], rejected=rejected_by_day[day])
            for day in (start_day + timedelta(days=offset) for offset in range(days))
        ],
    )
