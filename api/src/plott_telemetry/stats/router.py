from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from plott_telemetry.analytics.queries import (
    query_cli_commands,
    query_environment,
    query_ingest_health,
    query_mcp_tools,
    query_overview,
    query_sessions,
)
from plott_telemetry.auth import require_admin
from plott_telemetry.db.engine import get_session
from plott_telemetry.stats.schemas import (
    CliCommandUsage,
    ClientSessions,
    Environment,
    IngestHealth,
    McpToolUsage,
    Overview,
)

router = APIRouter(
    prefix="/v1/stats",
    tags=["stats"],
    dependencies=[Depends(require_admin)],
    responses={401: {"description": "Admin authentication required"}},
)

type Days = Annotated[int, Query(ge=1, le=180)]
type Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/overview", operation_id="get_stats_overview")
async def get_overview(session: Session, days: Days = 30) -> Overview:
    return await query_overview(session, days=days)


@router.get("/tools", operation_id="get_stats_tools")
async def get_tools(session: Session, days: Days = 30) -> list[McpToolUsage]:
    return await query_mcp_tools(session, days=days)


@router.get("/commands", operation_id="get_stats_commands")
async def get_commands(session: Session, days: Days = 30) -> list[CliCommandUsage]:
    return await query_cli_commands(session, days=days)


@router.get("/sessions", operation_id="get_stats_sessions")
async def get_sessions(session: Session, days: Days = 30) -> list[ClientSessions]:
    return await query_sessions(session, days=days)


@router.get("/environment", operation_id="get_stats_environment")
async def get_environment(session: Session, days: Days = 30) -> Environment:
    return await query_environment(session, days=days)


@router.get("/ingest-health", operation_id="get_stats_ingest_health")
async def get_ingest_health(session: Session, days: Days = 30) -> IngestHealth:
    return await query_ingest_health(session, days=days)
