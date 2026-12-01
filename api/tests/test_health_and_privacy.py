import asyncio
import json
import logging
from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from plott_telemetry.config import Settings
from plott_telemetry.db.models import Base, DailyUsageRollup
from plott_telemetry.main import create_app


async def test_health(client: AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_when_database_unavailable(database_url: str) -> None:
    missing_database = make_url(database_url).set(database="plott_missing_database")
    app = create_app(Settings(database_url=missing_database.render_as_string(hide_password=False)))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        response = await client.get("/healthz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


async def test_migration_round_trip(app: FastAPI, migration_config: Config) -> None:
    engine: AsyncEngine = app.state.engine
    await engine.dispose()

    def migrate() -> None:
        sync_engine = create_engine(migration_config.attributes["database_url"])
        try:
            command.downgrade(migration_config, "base")
            assert set(Base.metadata.tables).isdisjoint(inspect(sync_engine).get_table_names())
        finally:
            sync_engine.dispose()
            command.upgrade(migration_config, "head")
        command.check(migration_config)

    await asyncio.to_thread(migrate)


async def test_database_sessions_use_utc(app: FastAPI) -> None:
    session: AsyncSession
    async with app.state.sessions() as session:
        assert await session.scalar(text("SHOW timezone")) == "UTC"


async def test_rollup_dimensions_with_nulls_are_unique(app: FastAPI) -> None:
    dimensions = {
        "day": date(2026, 12, 1),
        "event_type": "session.start",
        "surface": "cli",
        "plott_version": "1.0.0",
        "os": "darwin",
        "arch": "arm64",
        "node_version": "24.22",
        "ci": False,
        "event_count": 1,
        "unique_installs": 1,
        "unique_sessions": 1,
    }
    session: AsyncSession
    async with app.state.sessions() as session:
        session.add(DailyUsageRollup(**dimensions))
        await session.flush()
        session.add(DailyUsageRollup(**dimensions))
        with pytest.raises(IntegrityError, match="uq_daily_usage_rollups_dimensions"):
            await session.flush()


async def test_request_logs_exclude_request_data(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="httpx")
    caplog.set_level(logging.INFO, logger="plott_telemetry.request")
    headers = {
        "X-Forwarded-For": "192.0.2.1",
        "CF-Connecting-IP": "198.51.100.1",
        "User-Agent": "private-user-agent",
        "X-Custom-Header": "private-header-value",
    }

    assert (await client.get("/healthz?probe=private-query", headers=headers)).status_code == 200
    assert (
        await client.get("/secret-probe?probe=private-query", headers=headers)
    ).status_code == 404
    assert (await client.request("private-method", "/secret-probe")).status_code == 404

    messages = [record.getMessage() for record in caplog.records]
    for private_value in (*headers.values(), "private-query", "/secret-probe", "PRIVATE-METHOD"):
        assert all(private_value not in message for message in messages)

    entries = [json.loads(message) for message in messages]
    assert len(entries) == 3
    for entry, method, route, status in zip(
        entries,
        ("GET", "GET", "OTHER"),
        ("/healthz", "unmatched", "unmatched"),
        (200, 404, 404),
        strict=True,
    ):
        duration_ms = entry.pop("duration_ms")
        assert duration_ms >= 0
        assert entry == {"event": "request", "method": method, "route": route, "status": status}
