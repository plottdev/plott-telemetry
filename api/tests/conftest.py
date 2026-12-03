import asyncio
import os
import secrets
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from plott_telemetry.config import Settings
from plott_telemetry.main import create_app


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@127.0.0.1:54330/plott_telemetry_test",
    )


@pytest.fixture(scope="session")
def migration_config(database_url: str) -> Config:
    config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    return config


@pytest.fixture
def admin_token() -> str:
    return secrets.token_urlsafe(32)


@pytest.fixture
def admin_headers(admin_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
async def app(
    database_url: str, migration_config: Config, admin_token: str
) -> AsyncIterator[FastAPI]:
    app = create_app(Settings(database_url=database_url, admin_api_token=admin_token))
    started = asyncio.Event()
    shutdown = asyncio.Event()

    # The MCP task group must enter and exit in the same task.
    async def run_lifespan() -> None:
        try:
            async with app.router.lifespan_context(app):
                started.set()
                await shutdown.wait()
        finally:
            started.set()

    task = asyncio.create_task(run_lifespan())
    try:
        await started.wait()
        if task.done():
            await task
        yield app
    finally:
        shutdown.set()
        await task


@pytest.fixture(autouse=True)
async def clean_tables(app: FastAPI) -> None:
    engine: AsyncEngine = app.state.engine
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE raw_events, ingest_batches, ingest_rejections, daily_usage_rollups,"
                " active_rollups RESTART IDENTITY"
            )
        )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.fixture
async def telemetry_sample(client: AsyncClient) -> None:
    tool = {"type": "mcp.tool", "tool": "batch_design"}
    response = await client.post(
        "/v1/events",
        json={
            "schema": 1,
            "installId": "a" * 64,
            "sessionId": "b" * 64,
            "batchId": "c" * 64,
            "seq": 1,
            "ageHours": 3,
            "context": {
                "plott": "1.0.0",
                "node": "24.22",
                "os": "darwin",
                "arch": "arm64",
                "ci": False,
                "mcpClient": "codex",
            },
            "events": [
                {"type": "session.start", "surface": "mcp"},
                tool | {"ok": True, "count": 5},
                tool | {"ok": False, "count": 2, "error": "document_not_open"},
                {"type": "cli.command", "command": "export", "ok": True},
                tool | {"tool": "unlisted", "ok": True, "count": 1},
                {"type": "session.end", "reason": "stdin"},
            ],
        },
    )
    assert response.status_code == 204
