from typing import Annotated

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.requests import HTTPConnection
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from plott_telemetry.analytics.queries import (
    query_cli_commands,
    query_environment,
    query_ingest_health,
    query_mcp_tools,
    query_overview,
    query_sessions,
)
from plott_telemetry.auth import admin_bearer, bearer_is_admin, unauthorized
from plott_telemetry.config import Settings
from plott_telemetry.stats.schemas import (
    CliCommandUsage,
    ClientSessions,
    Environment,
    IngestHealth,
    McpToolUsage,
    Overview,
)

Days = Annotated[int, Field(ge=1, le=180, strict=True)]


class AdminMcpTransport:
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = HTTPConnection(scope)
        credentials = await admin_bearer(request)
        if not bearer_is_admin(credentials, self.settings.admin_api_token):
            raise unauthorized()

        # The SDK logs the raw Content-Type when its transport check fails.
        content_type = request.headers.get("content-type", "").lower()
        if scope["method"] == "POST" and not content_type.startswith("application/json"):
            await Response("Invalid Content-Type header", status_code=400)(scope, receive, send)
            return

        await self.app({**scope, "path": scope["path"].removesuffix("/")}, receive, send)


def build_mcp(app: FastAPI, settings: Settings) -> FastMCP[None]:
    mcp = FastMCP[None](
        "Plott Telemetry",
        log_level=settings.log_level,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    @mcp.tool(annotations=read_only)
    async def get_overview(days: Days = 7) -> Overview:
        """Summarize usage over UTC days through today and the same span one period earlier."""
        async with app.state.sessions() as session:
            return await query_overview(session, days=days)

    @mcp.tool(annotations=read_only)
    async def get_mcp_tool_health(days: Days = 7) -> list[McpToolUsage]:
        """Return MCP tool call counts, failure rates, and error codes by tool."""
        async with app.state.sessions() as session:
            return await query_mcp_tools(session, days=days)

    @mcp.tool(annotations=read_only)
    async def get_cli_usage(days: Days = 7) -> list[CliCommandUsage]:
        """Return CLI command runs and success rates by command."""
        async with app.state.sessions() as session:
            return await query_cli_commands(session, days=days)

    @mcp.tool(annotations=read_only)
    async def get_sessions(days: Days = 7) -> list[ClientSessions]:
        """Return connected, active, and ended sessions and their end reasons by MCP client."""
        async with app.state.sessions() as session:
            return await query_sessions(session, days=days)

    @mcp.tool(annotations=read_only)
    async def get_adoption_breakdown(days: Days = 30) -> Environment:
        """Break down installs and event counts by version, platform, MCP client, and CI use."""
        async with app.state.sessions() as session:
            return await query_environment(session, days=days)

    @mcp.tool(annotations=read_only)
    async def get_ingest_health(days: Days = 7) -> IngestHealth:
        """Report accepted events, rejections by reason and UTC day, and late or missing batches."""
        async with app.state.sessions() as session:
            return await query_ingest_health(session, days=days)

    return mcp
