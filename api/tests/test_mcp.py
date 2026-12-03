import json
import logging
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from plott_telemetry.auth import SESSION_COOKIE
from plott_telemetry.config import Settings
from plott_telemetry.main import create_app


async def test_mcp_requires_bearer_on_both_paths(client: AsyncClient, admin_token: str) -> None:
    for path in ("/mcp", "/mcp/", "/mcp?x=1"):
        for method in ("GET", "POST", "DELETE"):
            response = await client.request(method, path)
            assert response.status_code == 401
            assert response.headers["www-authenticate"] == "Bearer"
            assert "location" not in response.headers

    login = await client.post("/v1/auth/session", json={"token": admin_token})
    cookie = login.cookies[SESSION_COOKIE]
    headers = {"Cookie": f"{SESSION_COOKIE}={cookie}"}
    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 200
    assert (await client.post("/mcp", headers=headers)).status_code == 401
    assert (
        await client.post("/mcp", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401


async def test_mcp_rejects_invalid_content_type_without_logging_it(
    client: AsyncClient, admin_headers: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    content_type = "text/private-client-header"
    response = await client.post("/mcp", headers=admin_headers | {"Content-Type": content_type})
    assert response.status_code == 400
    assert all(content_type not in record.getMessage() for record in caplog.records)


async def test_mcp_requests_log_their_route(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="plott_telemetry.request")
    for path in ("/mcp", "/mcp/"):
        assert (await client.post(path)).status_code == 401
    assert (await client.post("/mcp-probe")).status_code == 404

    routes = [
        json.loads(record.getMessage())["route"]
        for record in caplog.records
        if record.name == "plott_telemetry.request"
    ]
    assert routes == ["/mcp", "/mcp", "unmatched"]


@pytest.mark.usefixtures("telemetry_sample")
async def test_official_mcp_client_on_sequential_apps(
    database_url: str, admin_token: str, admin_headers: dict[str, str]
) -> None:
    tool_defaults = {
        "get_overview": 7,
        "get_mcp_tool_health": 7,
        "get_cli_usage": 7,
        "get_sessions": 7,
        "get_adoption_breakdown": 30,
        "get_ingest_health": 7,
    }
    for path in ("/mcp", "/mcp/"):
        app = create_app(Settings(database_url=database_url, admin_api_token=admin_token))
        url = f"https://telemetry.plott.dev{path}"
        async with (
            app.router.lifespan_context(app),
            AsyncClient(transport=ASGITransport(app=app), headers=admin_headers) as http,
            streamable_http_client(url, http_client=http) as (read, write, session_id),
            ClientSession(read, write, read_timeout_seconds=timedelta(seconds=5)) as session,
        ):
            initialized = await session.initialize()
            assert initialized.serverInfo.name == "Plott Telemetry"
            assert session_id() is None

            tools = (await session.list_tools()).tools
            assert {tool.name for tool in tools} == tool_defaults.keys()
            for tool in tools:
                assert tool.annotations is not None and tool.annotations.readOnlyHint is True
                assert tool.outputSchema is not None
                days = tool.inputSchema["properties"]["days"]
                assert (days["type"], days["minimum"], days["maximum"], days["default"]) == (
                    "integer",
                    1,
                    180,
                    tool_defaults[tool.name],
                )

            results = {}
            for name in tool_defaults:
                result = await session.call_tool(name, {"days": 2})
                assert not result.isError
                assert result.structuredContent is not None
                results[name] = result.structuredContent

            assert results["get_overview"]["current"]["mcp_tool_calls"] == 7
            tool = results["get_mcp_tool_health"]["result"][0]
            assert (tool["tool"], tool["ok_calls"], tool["error_calls"]) == ("batch_design", 5, 2)
            assert results["get_cli_usage"]["result"][0]["success_rate"] == 1.0
            assert results["get_adoption_breakdown"]["mcp_clients"] == [
                {"value": "codex", "unique_installs": 1, "event_count": 10}
            ]
            (sessions,) = results["get_sessions"]["result"]
            assert sessions["mcp_client"] == "codex"
            assert sessions["end_reasons"] == [{"reason": "stdin", "sessions": 1}]
            health = results["get_ingest_health"]
            assert (health["accepted_events"], health["rejected_events"]) == (5, 1)
            assert (health["late_batches"], health["sessions_with_missing_batches"]) == (1, 1)
            assert health["reasons"] == [{"reason": "invalid_tool", "count": 1}]

            for days in (0, 181, True):
                assert (await session.call_tool("get_overview", {"days": days})).isError
