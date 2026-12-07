#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export COMPOSE_PROJECT_NAME=plott-telemetry-smoke
export POSTGRES_PORT=54339 API_PORT=18000 WEB_PORT=18080
ADMIN_API_TOKEN="$(openssl rand -hex 32)"
export ADMIN_API_TOKEN
export COOKIE_SECURE=false CORS_ORIGINS='[]' LOG_LEVEL=INFO

compose() {
  docker compose --env-file /dev/null -f docker-compose.yml "$@"
}

trap 'compose down -v --remove-orphans || exit 1' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
compose up -d --build --wait --wait-timeout 60 postgres api web
compose exec -T api alembic upgrade head
curl --fail --silent --show-error "http://127.0.0.1:$API_PORT/healthz" >/dev/null

echo "==> Checking HTTP ingestion and envelope limits"
compose exec -T api python - <<'PY'
from httpx import Client

tool = {"type": "mcp.tool", "tool": "batch_design"}
start = {"type": "session.start", "surface": "mcp"}
envelope = {
    "schema": 1,
    "installId": "a" * 64,
    "sessionId": "b" * 64,
    "context": {
        "plott": "1.0.0",
        "node": "24.22",
        "os": "darwin",
        "arch": "arm64",
        "ci": False,
        "mcpClient": "codex",
    },
    "events": [
        start,
        tool | {"ok": True, "count": 5},
        tool | {"ok": False, "error": "document_not_open", "count": 2},
        {"type": "cli.command", "command": "export", "ok": True},
    ],
}
headers = {
    "X-Forwarded-For": "203.0.113.42",
    "CF-Connecting-IP": "198.51.100.7",
    "User-Agent": "SecretTestAgent/9.9",
}
partial = [
    {"type": "cli.command", "command": "check", "ok": False},
    tool | {"tool": "unlisted", "ok": True, "count": 1},
    {"type": "unlisted"},
]

with Client(base_url="http://web", headers=headers, trust_env=False) as web:
    responses = [
        web.post("/v1/events", json=envelope),
        web.post("/v1/events", json=envelope | {"events": partial}),
        web.post("/v1/events", json=envelope | {"schema": 2}),
        web.post("/v1/events", content=b" " * 16385, headers={"Content-Type": "application/json"}),
        web.post("/v1/events", json=envelope | {"events": [start] * 201}),
    ]
    codes = [response.status_code for response in responses]
    assert codes == [204, 204, 400, 413, 400], codes

with Client(base_url="http://127.0.0.1:8000", headers=headers, trust_env=False) as api:
    response = api.get(
        "/private-smoke-probe",
        headers={
            "Connection": "Upgrade",
            "Upgrade": "websocket",
            "Sec-WebSocket-Version": "13",
            "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",
        },
    )
    assert response.status_code == 404, response.status_code
PY

compose exec -T api plott-telemetry rollup

echo "==> Checking REST, the dashboard proxy, and the MCP client"
curl --fail --silent --show-error "http://127.0.0.1:$WEB_PORT/tools" >/dev/null
compose exec -T api python -c "$(cat <<'PY'
import asyncio
import os
from datetime import timedelta

from httpx import AsyncClient, Client
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

token = os.environ["ADMIN_API_TOKEN"]
auth = {"Authorization": f"Bearer {token}"}
expected = {
    "installs": 1,
    "active_installs": 1,
    "sessions": 1,
    "active_sessions": 1,
    "mcp_tool_calls": 7,
    "mcp_error_calls": 2,
    "mcp_error_rate": 2 / 7,
    "cli_commands": 2,
}
with Client(base_url="http://127.0.0.1:8000", trust_env=False) as api:
    path = "/v1/stats/overview"
    assert api.get(path).status_code == 401
    assert api.get(path, headers=auth).raise_for_status().json()["current"] == expected
    health = api.get("/v1/stats/ingest-health", headers=auth).raise_for_status().json()
    assert (health["accepted_events"], health["rejected_events"]) == (5, 5), health
    assert {row["reason"]: row["count"] for row in health["reasons"]} == {
        "invalid_tool": 1,
        "unknown_type": 1,
        "unknown_schema": 1,
        "too_large": 1,
        "too_many_events": 1,
    }, health

host = {"Host": "telemetry.plott.dev"}
with Client(base_url="http://web", headers=host, trust_env=False) as web:
    index = web.get("/").raise_for_status().text
    assert '<div id="root"></div>' in index and "/assets/" in index
    assert web.get("/tools").raise_for_status().text == index
    assert web.get("/v1/auth/me").status_code == 401
    assert web.post("/mcp").status_code == 401
    login = web.post("/v1/auth/session", json={"token": token}).raise_for_status()
    assert "httponly" in login.headers["set-cookie"].lower()
    assert web.get("/v1/auth/me").raise_for_status().json() == {"authenticated": True}


async def check_mcp():
    async with (
        AsyncClient(headers=auth | host, trust_env=False, timeout=10) as http,
        streamable_http_client("http://web/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write, read_timeout_seconds=timedelta(seconds=10)) as session,
    ):
        initialized = await session.initialize()
        assert initialized.serverInfo.name == "Plott Telemetry"
        tools = (await session.list_tools()).tools
        assert {tool.name for tool in tools} == {
            "get_overview",
            "get_mcp_tool_health",
            "get_cli_usage",
            "get_sessions",
            "get_adoption_breakdown",
            "get_ingest_health",
        }
        overview = await session.call_tool("get_overview")
        assert not overview.isError and overview.structuredContent["current"] == expected
        usage = await session.call_tool("get_mcp_tool_health")
        assert not usage.isError
        assert usage.structuredContent["result"] == [
            {
                "tool": "batch_design",
                "total_calls": 7,
                "ok_calls": 5,
                "error_calls": 2,
                "error_rate": 2 / 7,
                "errors": [{"error_code": "document_not_open", "count": 2}],
            }
        ]


asyncio.run(check_mcp())
PY
)"

echo "==> Checking log privacy in api, web, and postgres"
logs="$(compose logs --no-color api web postgres 2>&1)"
if grep -Fq -e '203.0.113.42' -e '198.51.100.7' -e 'SecretTestAgent/9.9' \
    -e '/private-smoke-probe' <<<"$logs"; then
  echo "Smoke test failed: private request data found in container logs." >&2
  exit 1
fi
if ! grep -Fq '"route": "/v1/events", "status": 204' <<<"$logs"; then
  echo "Smoke test failed: expected structured request log is missing." >&2
  exit 1
fi

echo "==> Docker smoke test passed."
