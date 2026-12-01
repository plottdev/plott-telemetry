import os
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
async def app(database_url: str, migration_config: Config) -> AsyncIterator[FastAPI]:
    app = create_app(Settings(database_url=database_url))
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture(autouse=True)
async def clean_tables(app: FastAPI) -> None:
    engine: AsyncEngine = app.state.engine
    async with engine.begin() as connection:
        await connection.execute(
            text("TRUNCATE raw_events, ingest_rejections, daily_usage_rollups RESTART IDENTITY")
        )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
