from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby

from sqlalchemy import BigInteger, String, func, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics import utc_day, utc_now, utc_today
from plott_telemetry.db.models import IngestBatch, IngestRejection, RawEvent
from plott_telemetry.stats.schemas import (
    CliCommandUsage,
    ClientSessions,
    DailyIngest,
    DailyUsage,
    EndReasonCount,
    Environment,
    IngestHealth,
    McpToolUsage,
    Overview,
    RejectionCount,
    ToolError,
    UsageTotals,
)

# A session that only connected sends session.start and nothing else.
ACTIVE_EVENTS = ("mcp.tool", "cli.command")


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
        .where(
            RawEvent.received_hour >= start - timedelta(days=days),
            RawEvent.received_hour < end,
            # Today is still in progress, so the previous period ends at the same elapsed hour.
            or_(
                RawEvent.received_hour >= start,
                RawEvent.received_hour <= utc_now(now) - timedelta(days=days),
            ),
        )
        .subquery()
    )
    day = events.c.day
    current = day >= start_day
    mcp = events.c.event_type == "mcp.tool"
    active = events.c.event_type.in_(ACTIVE_EVENTS)
    rows = await session.execute(
        select(
            current,
            day,
            func.count(events.c.install_id.distinct()),
            func.count(events.c.install_id.distinct()).filter(active),
            func.count(events.c.session_id.distinct()),
            func.count(events.c.session_id.distinct()).filter(active),
            func.coalesce(func.sum(events.c.count).filter(mcp), 0),
            func.coalesce(func.sum(events.c.count).filter(mcp, events.c.ok.is_(False)), 0),
            func.coalesce(func.sum(events.c.count).filter(events.c.event_type == "cli.command"), 0),
        ).group_by(func.grouping_sets(tuple_(current), tuple_(current, day)))
    )
    totals = {True: UsageTotals(), False: UsageTotals()}
    daily: dict[date, DailyUsage] = {}
    for (
        is_current,
        bucket,
        installs,
        active_installs,
        sessions,
        active_sessions,
        mcp_calls,
        errors,
        commands,
    ) in rows:
        if bucket is None:
            totals[is_current] = UsageTotals(
                installs=installs,
                active_installs=active_installs,
                sessions=sessions,
                active_sessions=active_sessions,
                mcp_tool_calls=mcp_calls,
                mcp_error_calls=errors,
                mcp_error_rate=_rate(errors, mcp_calls),
                cli_commands=commands,
            )
        elif is_current:
            daily[bucket] = DailyUsage(
                day=bucket,
                installs=installs,
                active_installs=active_installs,
                sessions=sessions,
                active_sessions=active_sessions,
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


async def query_sessions(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> list[ClientSessions]:
    start, end = _window(days, now)
    per_session = (
        select(
            RawEvent.mcp_client,
            func.bool_or(RawEvent.event_type.in_(ACTIVE_EVENTS)).label("active"),
            # A process ends once. If it ever reports twice, the session still counts once.
            func.min(RawEvent.error_code)
            .filter(RawEvent.event_type == "session.end")
            .label("end_reason"),
        )
        .where(RawEvent.received_hour >= start, RawEvent.received_hour < end)
        .group_by(RawEvent.mcp_client, RawEvent.session_id)
        .subquery()
    )
    sessions = func.count()
    rows = await session.execute(
        select(
            per_session.c.mcp_client,
            per_session.c.end_reason,
            sessions,
            func.count().filter(per_session.c.active),
        )
        .group_by(per_session.c.mcp_client, per_session.c.end_reason)
        .order_by(sessions.desc(), per_session.c.end_reason)
    )
    clients: dict[str | None, ClientSessions] = {}
    for mcp_client, end_reason, connected, active in rows:
        client = clients.setdefault(
            mcp_client,
            ClientSessions(
                mcp_client=mcp_client,
                connected_sessions=0,
                active_sessions=0,
                ended_sessions=0,
                end_reasons=[],
            ),
        )
        client.connected_sessions += connected
        client.active_sessions += active
        if end_reason is not None:
            client.ended_sessions += connected
            client.end_reasons.append(EndReasonCount(reason=end_reason, sessions=connected))
    return sorted(
        clients.values(), key=lambda client: (-client.connected_sessions, client.mcp_client or "")
    )


async def query_environment(
    session: AsyncSession, *, days: int = 30, now: datetime | None = None
) -> Environment:
    start, end = _window(days, now)
    dimensions = {
        "plott_versions": RawEvent.plott_version,
        "mcp_clients": RawEvent.mcp_client,
        "os": RawEvent.os,
        "arch": RawEvent.arch,
        "node_versions": RawEvent.node_version,
        "ci": RawEvent.ci,
    }
    # One row per install and environment is small enough to regroup six ways after a single scan.
    per_install = (
        select(
            *(column.label(name) for name, column in dimensions.items()),
            RawEvent.install_id,
            func.sum(RawEvent.count).label("events"),
        )
        .where(RawEvent.received_hour >= start, RawEvent.received_hour < end)
        .group_by(*dimensions.values(), RawEvent.install_id)
        .subquery()
    )
    columns = [per_install.c[name] for name in dimensions]
    installs = func.count(per_install.c.install_id.distinct())
    rows = await session.execute(
        select(*columns, installs, func.sum(per_install.c.events).cast(BigInteger))
        .group_by(func.grouping_sets(*(tuple_(column) for column in columns)))
        .order_by(installs.desc(), *columns)
    )
    buckets: dict[str, list[dict[str, object]]] = {name: [] for name in dimensions}
    for *values, unique_installs, event_count in rows:
        # Each grouping set fills one column. Events without an MCP client fill none.
        for name, value in zip(dimensions, values, strict=True):
            if value is not None:
                buckets[name].append(
                    {"value": value, "unique_installs": unique_installs, "event_count": event_count}
                )
    return Environment.model_validate(buckets)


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
    duplicate_batches = 0
    for day, reason, count in await session.execute(accepted.union_all(rejected)):
        if reason is None:
            accepted_by_day[day] = count
        elif reason == "duplicate_batch":
            # A re-send means the first delivery worked. As a rejection it would hide real ones.
            duplicate_batches += count
        else:
            rejected_by_day[day] += count
            reasons[reason] += count

    # shortcut: compares only batches received in the window, so a session that began before it
    # can look incomplete. Scan the whole session if that noise starts to matter.
    per_session = (
        select(
            func.count().filter(IngestBatch.age_hours >= 1).label("late"),
            (func.count(IngestBatch.seq.distinct()) < func.max(IngestBatch.seq) + 1).label(
                "missing"
            ),
        )
        .where(IngestBatch.received_hour >= start, IngestBatch.received_hour < end)
        .group_by(IngestBatch.session_id)
        .subquery()
    )
    batches = await session.execute(
        select(
            func.coalesce(func.sum(per_session.c.late), 0).cast(BigInteger),
            func.count().filter(per_session.c.missing),
        )
    )
    late_batches, sessions_with_missing_batches = batches.one()

    accepted_total = accepted_by_day.total()
    rejected_total = rejected_by_day.total()
    return IngestHealth(
        accepted_events=accepted_total,
        rejected_events=rejected_total,
        rejection_rate=_rate(rejected_total, accepted_total + rejected_total),
        duplicate_batches=duplicate_batches,
        late_batches=late_batches,
        sessions_with_missing_batches=sessions_with_missing_batches,
        reasons=[
            RejectionCount(reason=reason, count=count)
            for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
        ],
        daily=[
            DailyIngest(day=day, accepted=accepted_by_day[day], rejected=rejected_by_day[day])
            for day in (start_day + timedelta(days=offset) for offset in range(days))
        ],
    )
