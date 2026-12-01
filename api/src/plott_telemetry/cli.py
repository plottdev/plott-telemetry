import argparse
import asyncio
import json
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from plott_telemetry.analytics.rollup import run_rollup
from plott_telemetry.config import Settings
from plott_telemetry.db.engine import create_engine
from plott_telemetry.db.models import DailyUsageRollup, RawEvent
from plott_telemetry.ingest.router import record_rejections
from plott_telemetry.ingest.schema import (
    COMMANDS,
    ERRORS,
    MCP_CLIENTS,
    TOOLS,
    Event,
    RejectionReason,
)
from plott_telemetry.main import app


async def _seed(session: AsyncSession, *, days: int, seed: int, now: datetime) -> None:
    rng = Random(seed)
    tools = sorted(TOOLS)
    tool_weights = [
        {"batch_design": 18, "batch_get": 12, "get_screenshot": 9, "read_guide": 6}.get(tool, 1)
        for tool in tools
    ]
    clients = sorted(MCP_CLIENTS)
    client_weights = [
        {"claude-code": 30, "codex": 24, "cursor": 16, "vscode": 12}.get(client, 2)
        for client in clients
    ]
    commands = sorted(COMMANDS - {"mcp"})
    errors = sorted(ERRORS)
    rejection_reasons: tuple[RejectionReason, ...] = ("invalid_tool", "invalid_count", "too_large")
    installs = []
    for _ in range(75):
        os = rng.choices(("darwin", "linux", "win32"), (55, 30, 15))[0]
        installs.append(
            {
                "schema_version": 1,
                "install_id": f"{rng.getrandbits(256):064x}",
                "plott_version": rng.choices(("0.1.0", "0.2.0", "0.2.1"), (1, 3, 10))[0],
                "node_version": rng.choices(("22.19", "24.22", "25.2"), (3, 10, 1))[0],
                "os": os,
                "arch": "arm64" if os == "darwin" and rng.random() < 0.9 else "x64",
                "ci": os == "linux" and rng.random() < 0.4,
            }
        )

    for offset in range(days - 1, -1, -1):
        day = now.date() - timedelta(days=offset)
        rows = []
        sample_size = 12 if day.weekday() >= 5 else 24
        for profile in rng.sample(installs, sample_size):
            surface = rng.choices(("mcp", "cli"), (4, 1))[0]
            is_mcp = surface == "mcp"
            context = {
                **profile,
                "received_hour": datetime(
                    day.year, day.month, day.day, rng.randrange(24) if offset else 0, tzinfo=UTC
                ),
                "session_id": f"{rng.getrandbits(256):064x}",
                "mcp_client": rng.choices(clients, client_weights)[0] if is_mcp else None,
                "mcp_client_version": rng.choice(("1.4", "2.0", "2.1")) if is_mcp else None,
            }
            events = [Event("session.start", surface=surface)]
            if is_mcp:
                for tool in dict.fromkeys(rng.choices(tools, tool_weights, k=rng.randint(2, 6))):
                    count = rng.randint(1, 20)
                    ok = rng.random() >= 0.08
                    events.append(
                        Event(
                            "mcp.tool",
                            tool=tool,
                            ok=ok,
                            count=count if ok else rng.randint(1, 3),
                            error_code=None if ok else rng.choice(errors),
                        )
                    )
            else:
                events.append(
                    Event("cli.command", command=rng.choice(commands), ok=rng.random() >= 0.06)
                )
            rows.extend({**context, **asdict(event)} for event in events)
        await session.execute(insert(RawEvent), rows, execution_options={"render_nulls": True})
        if offset == days - 1 or rng.random() < 0.25:
            await record_rejections(
                session,
                datetime(day.year, day.month, day.day, tzinfo=UTC),
                {rng.choice(rejection_reasons): rng.randint(1, 4)},
            )


async def _run_database_command(args: argparse.Namespace) -> None:
    engine = create_engine(Settings())
    sessions = async_sessionmaker(engine)
    try:
        async with sessions.begin() as session:
            if args.command == "seed":
                now = datetime.now(UTC)
                if not 1 <= args.days <= now.date().toordinal():
                    raise SystemExit("--days must be positive and within the calendar range")
                start = now.date() - timedelta(days=args.days - 1)
                # Backdated seed rows would invalidate existing completed-day aggregates.
                rolled_day = await session.scalar(
                    select(DailyUsageRollup.day)
                    .where(DailyUsageRollup.day.between(start, now.date()))
                    .limit(1)
                )
                if rolled_day is not None:
                    raise SystemExit(
                        "Seed range overlaps completed rollups. Use a fresh local database."
                    )
                await _seed(session, days=args.days, seed=args.seed, now=now)
                summary = await run_rollup(session, now=now, purge_raw=False)
            else:
                summary = await run_rollup(session, purge_raw=not args.no_purge)
    finally:
        await engine.dispose()
    print(json.dumps(asdict(summary), separators=(",", ":")))


def main() -> None:
    parser = argparse.ArgumentParser(prog="plott-telemetry")
    commands = parser.add_subparsers(dest="command", required=True)
    rollup = commands.add_parser(
        "rollup", help="Roll up completed UTC days and apply raw retention"
    )
    rollup.add_argument("--no-purge", action="store_true", help="Keep raw events")
    seed = commands.add_parser(
        "seed",
        help="Generate synthetic telemetry in a local database",
        description="Insert synthetic telemetry into a UTC window with no completed rollups.",
    )
    seed.add_argument("--days", type=int, default=45, help="UTC days including today (default: 45)")
    seed.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    export = commands.add_parser("export-openapi", help="Export the OpenAPI schema as JSON")
    export.add_argument("--output", type=Path, help="Write to this path instead of stdout")
    args = parser.parse_args()
    if args.command == "export-openapi":
        schema = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
        if args.output is None:
            print(schema, end="")
        else:
            args.output.write_text(schema, encoding="utf-8")
    else:
        asyncio.run(_run_database_command(args))
