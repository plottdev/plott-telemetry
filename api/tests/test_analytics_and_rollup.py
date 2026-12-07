import asyncio
import json
import sys
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics.queries import (
    query_cli_commands,
    query_environment,
    query_ingest_health,
    query_mcp_tools,
    query_overview,
    query_sessions,
)
from plott_telemetry.analytics.rollup import RollupSummary, run_rollup
from plott_telemetry.cli import _seed
from plott_telemetry.db.models import (
    ActiveRollup,
    DailyUsageRollup,
    IngestBatch,
    IngestRejection,
    RawEvent,
)
from plott_telemetry.stats.schemas import (
    CliCommandUsage,
    ClientSessions,
    DailyIngest,
    DailyUsage,
    EndReasonCount,
    EnvironmentBucket,
    McpToolUsage,
    RejectionCount,
    ToolError,
    UsageTotals,
)

NOW = datetime(2026, 4, 5, 0, 30, tzinfo=UTC)
TODAY = NOW.date()


@pytest.fixture
async def session(app: FastAPI) -> AsyncIterator[AsyncSession]:
    async with app.state.sessions() as session:
        yield session


def hour(offset: int, utc_hour: int = 0) -> datetime:
    return NOW.replace(hour=utc_hour, minute=0) + timedelta(days=offset)


def event(offset: int, utc_hour: int = 0, /, **fields: object) -> RawEvent:
    return RawEvent(
        **(
            {
                "received_hour": hour(offset, utc_hour),
                "schema_version": 1,
                "install_id": "a" * 64,
                "session_id": "1" * 64,
                "event_type": "mcp.tool",
                "tool": "batch_design",
                "ok": True,
                "count": 1,
                "plott_version": "0.2.1",
                "node_version": "24.22",
                "os": "darwin",
                "arch": "arm64",
                "ci": False,
                "mcp_client": "codex",
            }
            | fields
        )
    )


def batch(batch_id: str, offset: int, utc_hour: int = 0, /, **fields: object) -> IngestBatch:
    return IngestBatch(
        **(
            {
                "batch_id": batch_id * 64,
                "session_id": "1" * 64,
                "received_hour": hour(offset, utc_hour),
            }
            | fields
        )
    )


async def test_rollup_catches_up_and_is_idempotent(session: AsyncSession) -> None:
    session.add_all(
        [
            event(-9, count=7),
            event(-9, 23, count=2),
            event(-9, count=3, session_id="2" * 64),
            event(-9, count=5, install_id="b" * 64, session_id="3" * 64),
            event(-9, count=4, tool="get_screenshot"),
            event(-2, count=6, ok=False, error_code="document_not_open"),
            event(0, count=99),
        ]
    )
    await session.commit()

    async with session.begin():
        assert await run_rollup(session, now=NOW) == RollupSummary(2, 3, 0)
    async with session.begin():
        assert await run_rollup(session, now=NOW) == RollupSummary(0, 0, 0)

    rows = await session.scalars(
        select(DailyUsageRollup).order_by(DailyUsageRollup.day, DailyUsageRollup.tool)
    )
    assert [
        (row.day, row.tool, row.event_count, row.unique_installs, row.unique_sessions)
        for row in rows
    ] == [
        (hour(-9).date(), "batch_design", 17, 2, 3),
        (hour(-9).date(), "get_screenshot", 4, 1, 1),
        (hour(-2).date(), "batch_design", 6, 1, 1),
    ]


async def test_rollup_counts_each_active_install_once_per_utc_day_and_month(
    session: AsyncSession,
) -> None:
    other = {"install_id": "b" * 64, "session_id": "2" * 64}
    new_month = {"install_id": "c" * 64, "session_id": "3" * 64}
    session.add_all(
        [
            event(-9),
            event(-9, tool="get_screenshot"),
            event(-8),
            event(-8, **other),
            event(-4, **new_month),  # 00:00 UTC on April 1, still March 31 in Sao Paulo.
            event(0),
        ]
    )
    await session.commit()
    await session.execute(text("SET TIME ZONE 'America/Sao_Paulo'"))
    actives = select(
        ActiveRollup.period,
        ActiveRollup.period_start,
        ActiveRollup.unique_installs,
        ActiveRollup.unique_sessions,
    ).order_by(ActiveRollup.period, ActiveRollup.period_start)

    await run_rollup(session, now=NOW)
    await run_rollup(session, now=NOW)
    march = [
        ("day", hour(-9).date(), 1, 1),
        ("day", hour(-8).date(), 2, 2),
        ("day", hour(-4).date(), 1, 1),
        ("month", date(2026, 3, 1), 2, 2),
    ]
    assert (await session.execute(actives)).all() == march

    await run_rollup(session, now=NOW + timedelta(days=30))
    assert (await session.execute(actives)).all() == [
        *march[:3],
        ("day", TODAY, 1, 1),
        march[3],
        ("month", date(2026, 4, 1), 2, 2),
    ]


async def test_rollup_retains_365_utc_days_and_preserves_history(session: AsyncSession) -> None:
    session.add_all(
        [
            event(-402, count=15),
            event(-366, 23, count=6),
            event(-365, count=3),
            event(0),
            batch("a", -366, 23),
            batch("b", -365),
        ]
    )
    await session.commit()

    async with session.begin():
        assert await run_rollup(session, now=NOW) == RollupSummary(3, 3, 2)
        assert list(await session.scalars(select(IngestBatch.batch_id))) == ["b" * 64]
        assert list(
            await session.scalars(select(RawEvent.received_hour).order_by(RawEvent.received_hour))
        ) == [hour(-365), hour(0)]
    async with session.begin():
        assert await run_rollup(session, now=NOW + timedelta(days=365)) == RollupSummary(1, 1, 1)

    rows = await session.execute(
        select(DailyUsageRollup.day, DailyUsageRollup.event_count).order_by(DailyUsageRollup.day)
    )
    assert rows.all() == [
        (hour(-402).date(), 15),
        (hour(-366).date(), 6),
        (hour(-365).date(), 3),
        (TODAY, 1),
    ]


async def test_overlapping_rollups_write_once(app: FastAPI, session: AsyncSession) -> None:
    session.add_all([event(-400, count=5), event(-1, tool="get_screenshot")])
    await session.commit()

    async def roll_up() -> RollupSummary:
        async with app.state.sessions.begin() as worker:
            return await run_rollup(worker, now=NOW)

    results = await asyncio.gather(roll_up(), roll_up())
    assert sorted(result.days_processed for result in results) == [0, 2]
    assert sum(result.rollup_rows_written for result in results) == 2
    assert sum(result.raw_rows_purged for result in results) == 1
    assert await session.scalar(select(func.count()).select_from(DailyUsageRollup)) == 2


async def test_rollup_and_purge_rollback_together(session: AsyncSession) -> None:
    session.add(event(-400, count=5))
    await session.commit()

    assert await run_rollup(session, now=NOW) == RollupSummary(1, 1, 1)
    await session.rollback()
    assert await session.scalar(select(func.count()).select_from(DailyUsageRollup)) == 0
    assert await session.scalar(select(RawEvent.count)) == 5


async def test_analytics_empty(session: AsyncSession) -> None:
    overview = await query_overview(session, days=180, now=NOW)
    assert overview.current == overview.previous == UsageTotals()
    assert overview.daily == [DailyUsage(day=hour(offset).date()) for offset in range(-179, 1)]

    assert await query_mcp_tools(session, days=1, now=NOW) == []
    assert await query_cli_commands(session, days=1, now=NOW) == []
    assert await query_sessions(session, days=1, now=NOW) == []
    assert all(
        value == []
        for value in (await query_environment(session, days=1, now=NOW)).model_dump().values()
    )

    health = await query_ingest_health(session, days=2, now=NOW)
    assert health.accepted_events == health.rejected_events == health.rejection_rate == 0
    assert health.late_batches == health.sessions_with_missing_batches == 0
    assert health.duplicate_batches == 0
    assert health.reasons == []
    assert health.daily == [
        DailyIngest(day=hour(-1).date(), accepted=0, rejected=0),
        DailyIngest(day=TODAY, accepted=0, rejected=0),
    ]


async def test_overview_compares_the_same_elapsed_span(session: AsyncSession) -> None:
    session.add_all(
        [
            event(-13, 23, count=2),
            event(-7, count=3),
            # NOW is 00:30, so the rest of that day has no counterpart in the current period.
            event(-7, 1, count=100, install_id="b" * 64, session_id="2" * 64),
            event(-6, count=7),
            event(0),
        ]
    )
    await session.commit()

    overview = await query_overview(session, days=7, now=NOW)
    assert overview.current == UsageTotals(
        installs=1, active_installs=1, sessions=1, active_sessions=1, mcp_tool_calls=8
    )
    assert overview.previous == UsageTotals(
        installs=1, active_installs=1, sessions=1, active_sessions=1, mcp_tool_calls=5
    )


async def test_sessions_by_client_separate_connected_active_and_ended(
    session: AsyncSession,
) -> None:
    start = {"event_type": "session.start", "tool": None, "surface": "mcp", "ok": None}

    def end(reason: str) -> dict[str, object]:
        return {"event_type": "session.end", "tool": None, "ok": None, "error_code": reason}

    cli = {"mcp_client": None, "session_id": "5" * 64}
    session.add_all(
        [
            event(-2, **end("error")),
            event(-1, **start, mcp_client="claude-code", session_id="4" * 64, install_id="c" * 64),
            event(0, **start),
            event(0),
            event(0, **end("stdin")),
            event(0, **start, session_id="2" * 64),
            event(0, **end("sigterm"), session_id="2" * 64),
            event(0, session_id="3" * 64),
            event(0, ok=False, error_code="document_not_open", session_id="6" * 64),
            event(0, **end("stdin"), session_id="6" * 64),
            event(0, event_type="cli.command", tool=None, command="export", **cli),
            event(0, **end("other"), **cli),
        ]
    )
    await session.commit()

    assert await query_sessions(session, days=2, now=NOW) == [
        ClientSessions(
            mcp_client="codex",
            connected_sessions=4,
            active_sessions=3,
            ended_sessions=3,
            end_reasons=[
                EndReasonCount(reason="stdin", sessions=2),
                EndReasonCount(reason="sigterm", sessions=1),
            ],
        ),
        ClientSessions(
            mcp_client=None,
            connected_sessions=1,
            active_sessions=1,
            ended_sessions=1,
            end_reasons=[EndReasonCount(reason="other", sessions=1)],
        ),
        ClientSessions(
            mcp_client="claude-code",
            connected_sessions=1,
            active_sessions=0,
            ended_sessions=0,
            end_reasons=[],
        ),
    ]

    overview = await query_overview(session, days=2, now=NOW)
    assert (overview.current.sessions, overview.current.active_sessions) == (6, 4)
    assert [(day.sessions, day.active_sessions) for day in overview.daily] == [(1, 0), (5, 4)]
    assert (overview.previous.sessions, overview.previous.active_sessions) == (1, 0)
    # An install that only connected counts as installed, not as active.
    assert (overview.current.installs, overview.current.active_installs) == (2, 1)
    assert [(day.installs, day.active_installs) for day in overview.daily] == [(1, 0), (1, 1)]
    assert (overview.previous.installs, overview.previous.active_installs) == (1, 0)

    # An end reason shares the error_code column and must not read as a tool error.
    (tool,) = await query_mcp_tools(session, days=2, now=NOW)
    assert tool.errors == [ToolError(error_code="document_not_open", count=1)]


async def test_ingest_health_counts_late_batches_and_sessions_with_gaps(
    session: AsyncSession,
) -> None:
    gap = {"session_id": "2" * 64}
    session.add_all(
        [
            batch("0", -2, seq=0, age_hours=9, session_id="5" * 64),
            batch("1", -1, seq=0, age_hours=0),
            batch("2", -1, seq=1, age_hours=1),
            batch("3", 0, seq=2),
            batch("4", 0, seq=0, age_hours=0, **gap),
            batch("5", 0, seq=2, age_hours=30, **gap),
            batch("6", 0, session_id="3" * 64),
            batch("7", 0, seq=1, session_id="4" * 64),
        ]
    )
    await session.commit()

    health = await query_ingest_health(session, days=2, now=NOW)
    assert health.late_batches == 2
    assert health.sessions_with_missing_batches == 2


async def test_ingest_health_keeps_re_sent_batches_out_of_the_rejections(
    session: AsyncSession,
) -> None:
    session.add_all(
        [
            event(0),
            IngestRejection(received_hour=hour(-1), reason="duplicate_batch", count=4),
            IngestRejection(received_hour=hour(0), reason="duplicate_batch", count=1),
            IngestRejection(received_hour=hour(0), reason="too_large", count=1),
            IngestRejection(received_hour=hour(-9), reason="duplicate_batch", count=100),
        ]
    )
    await session.commit()

    health = await query_ingest_health(session, days=2, now=NOW)
    assert health.duplicate_batches == 5
    assert (health.accepted_events, health.rejected_events, health.rejection_rate) == (1, 1, 0.5)
    assert health.reasons == [RejectionCount(reason="too_large", count=1)]
    assert [day.rejected for day in health.daily] == [0, 1]


@pytest.mark.parametrize("days", [0, 181])
async def test_all_analytics_enforce_window(session: AsyncSession, days: int) -> None:
    for query in (
        query_overview,
        query_mcp_tools,
        query_cli_commands,
        query_sessions,
        query_environment,
        query_ingest_health,
    ):
        with pytest.raises(ValueError, match="between 1 and 180"):
            await query(session, days=days, now=NOW)


async def test_analytics_and_rollups_use_utc_days(session: AsyncSession) -> None:
    cli = {
        "event_type": "cli.command",
        "tool": None,
        "mcp_client": None,
        "arch": "x64",
    }
    linux = cli | {
        "command": "export",
        "install_id": "b" * 64,
        "session_id": "2" * 64,
        "plott_version": "0.2.0",
        "node_version": "22.19",
        "os": "linux",
        "ci": True,
    }
    session.add_all(
        [
            event(-8, count=100),
            event(-7, count=19),
            event(-4, **(cli | {"command": "check", "os": "win32"})),
            event(-3, event_type="session.start", tool=None, surface="mcp", ok=None),
            event(-3, count=9),
            event(-1, 23, ok=False, error_code="document_not_open", count=2),
            event(-1, 23, ok=False, error_code="invalid_arguments"),
            event(-1, 23, **linux),
            event(0, tool="get_screenshot", count=4, session_id="3" * 64),
            event(0, ok=False, error_code="document_not_open", session_id="3" * 64),
            event(0, ok=False, **linux),
            event(
                0,
                **(
                    cli
                    | {
                        "command": "new",
                        "install_id": "c" * 64,
                        "session_id": "4" * 64,
                        "os": "win32",
                    }
                ),
            ),
            event(1, count=100),
            IngestRejection(received_hour=hour(-4), reason="invalid_tool", count=100),
            IngestRejection(received_hour=hour(-1, 23), reason="too_large", count=2),
            IngestRejection(received_hour=hour(0), reason="too_large", count=1),
            IngestRejection(received_hour=hour(0), reason="invalid_tool", count=3),
            IngestRejection(received_hour=hour(1), reason="too_large", count=100),
        ]
    )
    await session.commit()
    await session.execute(text("SET TIME ZONE 'America/Sao_Paulo'"))
    local_now = NOW.astimezone(ZoneInfo("America/Sao_Paulo"))
    assert local_now.date() < TODAY
    window = {"days": 4, "now": local_now}

    overview = await query_overview(session, **window)
    assert overview.current == UsageTotals(
        installs=3,
        active_installs=3,
        sessions=4,
        active_sessions=4,
        mcp_tool_calls=17,
        mcp_error_calls=4,
        mcp_error_rate=4 / 17,
        cli_commands=3,
    )
    assert overview.previous == UsageTotals(
        installs=1,
        active_installs=1,
        sessions=1,
        active_sessions=1,
        mcp_tool_calls=19,
        cli_commands=1,
    )
    assert overview.daily == [
        DailyUsage(
            day=hour(-3).date(),
            installs=1,
            active_installs=1,
            sessions=1,
            active_sessions=1,
            mcp_calls=9,
        ),
        DailyUsage(day=hour(-2).date()),
        DailyUsage(
            day=hour(-1).date(),
            installs=2,
            active_installs=2,
            sessions=2,
            active_sessions=2,
            mcp_calls=3,
            mcp_errors=3,
            cli_commands=1,
        ),
        DailyUsage(
            day=TODAY,
            installs=3,
            active_installs=3,
            sessions=3,
            active_sessions=3,
            mcp_calls=5,
            mcp_errors=1,
            cli_commands=2,
        ),
    ]

    assert await query_mcp_tools(session, **window) == [
        McpToolUsage(
            tool="batch_design",
            total_calls=13,
            ok_calls=9,
            error_calls=4,
            error_rate=4 / 13,
            errors=[
                ToolError(error_code="document_not_open", count=3),
                ToolError(error_code="invalid_arguments", count=1),
            ],
        ),
        McpToolUsage(
            tool="get_screenshot", total_calls=4, ok_calls=4, error_calls=0, error_rate=0, errors=[]
        ),
    ]
    assert await query_cli_commands(session, **window) == [
        CliCommandUsage(command="export", total_runs=2, ok_runs=1, error_runs=1, success_rate=0.5),
        CliCommandUsage(command="new", total_runs=1, ok_runs=1, error_runs=0, success_rate=1),
    ]

    env = await query_environment(session, **window)
    for buckets, expected in (
        (env.plott_versions, [("0.2.1", 2, 19), ("0.2.0", 1, 2)]),
        (env.mcp_clients, [("codex", 1, 18)]),
        (env.os, [("darwin", 1, 18), ("linux", 1, 2), ("win32", 1, 1)]),
        (env.arch, [("x64", 2, 3), ("arm64", 1, 18)]),
        (env.node_versions, [("24.22", 2, 19), ("22.19", 1, 2)]),
    ):
        assert [
            (bucket.value, bucket.unique_installs, bucket.event_count) for bucket in buckets
        ] == expected
    assert env.ci == [
        EnvironmentBucket[bool](value=False, unique_installs=2, event_count=19),
        EnvironmentBucket[bool](value=True, unique_installs=1, event_count=2),
    ]

    health = await query_ingest_health(session, **window)
    assert health.accepted_events == 9
    assert health.rejected_events == 6
    assert health.rejection_rate == 6 / 15
    assert health.reasons == [
        RejectionCount(reason="invalid_tool", count=3),
        RejectionCount(reason="too_large", count=3),
    ]
    assert health.daily == [
        DailyIngest(day=hour(-3).date(), accepted=2, rejected=0),
        DailyIngest(day=hour(-2).date(), accepted=0, rejected=0),
        DailyIngest(day=hour(-1).date(), accepted=3, rejected=2),
        DailyIngest(day=TODAY, accepted=4, rejected=4),
    ]

    assert await run_rollup(session, now=local_now) == RollupSummary(5, 8, 0)
    rows = await session.execute(
        select(DailyUsageRollup.day, func.sum(DailyUsageRollup.event_count))
        .where(DailyUsageRollup.day >= hour(-3).date())
        .group_by(DailyUsageRollup.day)
        .order_by(DailyUsageRollup.day)
    )
    assert rows.all() == [(hour(-3).date(), 10), (hour(-1).date(), 4)]


async def run_cli(*args: str) -> bytes:
    executable = Path(sys.executable).with_name("plott-telemetry")
    process = await asyncio.create_subprocess_exec(
        executable, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode()
    return stdout


async def test_cli_seed_and_rollup(
    session: AsyncSession, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url)

    seeded = json.loads(await run_cli("seed", "--days", "4", "--seed", "42"))
    assert seeded["days_processed"] == 3  # Today is still in progress.
    assert seeded["rollup_rows_written"] > 3
    assert seeded["raw_rows_purged"] == 0

    events = await session.scalars(select(RawEvent))
    assert {row.event_type for row in events} == {"session.start", "mcp.tool", "cli.command"}
    assert await session.scalar(select(func.count(RawEvent.os.distinct()))) == 3
    result = await session.execute(select(func.count()).select_from(IngestRejection))
    assert result.scalar_one() > 0

    raw_events = select(func.count()).select_from(RawEvent)
    seeded_events = await session.scalar(raw_events)
    with pytest.raises(AssertionError, match="Seed needs an empty database"):
        await run_cli("seed")
    assert await session.scalar(raw_events) == seeded_events

    session.add(event(-500))
    await session.commit()
    summary = {"days_processed": 1, "rollup_rows_written": 1, "raw_rows_purged": 0}
    assert json.loads(await run_cli("rollup", "--no-purge")) == summary
    assert json.loads(await run_cli("rollup")) == {
        "days_processed": 0,
        "rollup_rows_written": 0,
        "raw_rows_purged": 1,
    }


async def test_seed_repeats_same_data_for_the_same_utc_window(session: AsyncSession) -> None:
    events = select(*(column for column in RawEvent.__table__.c if column.key != "id")).order_by(
        RawEvent.id
    )
    rejections = select(IngestRejection.__table__).order_by(
        IngestRejection.received_hour, IngestRejection.reason
    )
    await _seed(session, days=4, seed=42, now=NOW)
    expected_events = (await session.execute(events)).all()
    expected_rejections = (await session.execute(rejections)).all()
    await session.rollback()

    await _seed(session, days=4, seed=42, now=NOW)
    assert (await session.execute(events)).all() == expected_events
    assert (await session.execute(rejections)).all() == expected_rejections


async def test_cli_exports_openapi_without_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost:1/unreachable")
    output = tmp_path / "openapi.json"
    assert await run_cli("export-openapi", "--output", str(output)) == b""
    schema = json.loads(output.read_bytes())
    paths = schema["paths"]
    stats = {
        "overview": {"$ref": "#/components/schemas/Overview"},
        "tools": {"type": "array", "items": {"$ref": "#/components/schemas/McpToolUsage"}},
        "commands": {"type": "array", "items": {"$ref": "#/components/schemas/CliCommandUsage"}},
        "sessions": {"type": "array", "items": {"$ref": "#/components/schemas/ClientSessions"}},
        "environment": {"$ref": "#/components/schemas/Environment"},
        "ingest-health": {"$ref": "#/components/schemas/IngestHealth"},
    }
    assert set(paths) == {
        "/healthz",
        "/v1/events",
        "/v1/auth/me",
        "/v1/auth/session",
        *(f"/v1/stats/{route}" for route in stats),
    }
    operation_ids = {
        operation["operationId"] for path in paths.values() for operation in path.values()
    }
    assert len(operation_ids) == 11
    assert paths["/healthz"]["get"]["operationId"] == "get_healthz"
    assert paths["/v1/events"]["post"]["operationId"] == "ingest_events"
    security = [{"AdminBearer": []}, {"AdminSession": []}]
    for route, fields in stats.items():
        operation = paths[f"/v1/stats/{route}"]["get"]
        response_schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert all(response_schema[key] == value for key, value in fields.items())
        assert operation["security"] == security
        parameter = operation["parameters"][0]
        assert parameter["name"] == "days"
        assert (
            parameter["schema"] | {"minimum": 1, "maximum": 180, "default": 30}
            == parameter["schema"]
        )

    auth_schema = {"$ref": "#/components/schemas/Authenticated"}
    login = paths["/v1/auth/session"]["post"]
    me = paths["/v1/auth/me"]["get"]
    assert login["requestBody"]["required"] is True
    assert login["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SessionLogin"
    }
    login_schema = schema["components"]["schemas"]["SessionLogin"]
    assert login_schema["required"] == ["token"]
    assert login_schema["properties"]["token"]["type"] == "string"
    assert {"401", "413", "422"} <= login["responses"].keys()
    assert login["responses"]["422"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/HTTPValidationError"
    }
    assert all(
        operation["responses"]["200"]["content"]["application/json"]["schema"] == auth_schema
        for operation in (login, me)
    )
    assert me["security"] == security
    assert paths["/v1/auth/session"]["delete"]["security"] == security
    assert (
        await run_cli("export-openapi")
        == output.read_bytes()
        == (json.dumps(schema, indent=2, sort_keys=True) + "\n").encode()
    )
