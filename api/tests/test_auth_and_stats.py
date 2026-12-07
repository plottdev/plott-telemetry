import secrets
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from plott_telemetry.auth import SESSION_COOKIE, SESSION_SECONDS
from plott_telemetry.config import Settings
from plott_telemetry.main import create_app

STATS = ("overview", "tools", "commands", "sessions", "environment", "ingest-health")
SESSION = "/v1/auth/session"
ME = "/v1/auth/me"


@pytest.mark.usefixtures("telemetry_sample")
async def test_public_and_admin_routes(client: AsyncClient) -> None:
    for path in (ME, *(f"/v1/stats/{route}" for route in STATS)):
        response = await client.get(path)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert (await client.delete(SESSION)).status_code == 401
    assert (await client.post(SESSION, json={"token": "invalid"})).status_code == 401
    assert (await client.get("/healthz")).status_code == 200


async def test_empty_token_disables_admin(
    app: FastAPI,
    client: AsyncClient,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(app.state.settings, "admin_api_token", "")
    assert (await client.post(SESSION, json={"token": ""})).status_code == 401
    assert (await client.get(ME, headers=admin_headers)).status_code == 401
    assert (await client.get(ME, headers={"Authorization": "Bearer "})).status_code == 401


async def test_login_stops_reading_at_body_limit(client: AsyncClient) -> None:
    body = b'{"token":"x"}'.ljust(1024)
    headers = {"Content-Type": "application/json"}
    assert (await client.post(SESSION, content=body, headers=headers)).status_code == 401

    async def chunks() -> AsyncIterator[bytes]:
        yield body
        yield b"x"
        pytest.fail("Login read past the oversized chunk")

    response = await client.post(SESSION, content=chunks(), headers=headers)
    assert response.status_code == 413


@pytest.mark.parametrize("body", ['{"token":"TOKEN"', '{"token":{"value":"TOKEN"}}'])
async def test_invalid_login_body_hides_token(
    client: AsyncClient, admin_token: str, body: str
) -> None:
    response = await client.post(
        SESSION,
        content=body.replace("TOKEN", admin_token),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body"]
    assert admin_token not in response.text


def test_admin_token_minimum_length() -> None:
    short_token = "x" * 31
    with pytest.raises(ValidationError, match="at least 32 characters") as error:
        Settings(admin_api_token=short_token)
    assert short_token not in str(error.value)
    assert Settings(admin_api_token="").admin_api_token == ""
    token = "x" * 32
    assert Settings(admin_api_token=token).admin_api_token == token


@pytest.mark.usefixtures("telemetry_sample")
async def test_bearer_stats(client: AsyncClient, admin_headers: dict[str, str]) -> None:
    results = {}
    assert (await client.get(ME, headers=admin_headers)).json() == {"authenticated": True}
    for route in STATS:
        response = await client.get(f"/v1/stats/{route}?days=2", headers=admin_headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        results[route] = response.json()

    assert results["overview"]["current"] == {
        "installs": 1,
        "active_installs": 1,
        "sessions": 1,
        "active_sessions": 1,
        "mcp_tool_calls": 7,
        "mcp_error_calls": 2,
        "mcp_error_rate": 2 / 7,
        "cli_commands": 1,
    }
    assert results["overview"]["previous"]["active_installs"] == 0
    assert len(results["overview"]["daily"]) == 2
    assert results["tools"] == [
        {
            "tool": "batch_design",
            "total_calls": 7,
            "ok_calls": 5,
            "error_calls": 2,
            "error_rate": 2 / 7,
            "errors": [{"error_code": "document_not_open", "count": 2}],
        }
    ]
    assert results["commands"] == [
        {"command": "export", "total_runs": 1, "ok_runs": 1, "error_runs": 0, "success_rate": 1.0}
    ]
    assert results["sessions"] == [
        {
            "mcp_client": "codex",
            "connected_sessions": 1,
            "active_sessions": 1,
            "ended_sessions": 1,
            "end_reasons": [{"reason": "stdin", "sessions": 1}],
        }
    ]
    assert results["environment"] == {
        key: [{"value": value, "unique_installs": 1, "event_count": count}]
        for key, value, count in (
            ("plott_versions", "1.0.0", 10),
            ("mcp_clients", "codex", 10),
            ("os", "darwin", 10),
            ("arch", "arm64", 10),
            ("node_versions", "24.22", 10),
            ("ci", False, 10),
        )
    }
    health = results["ingest-health"]
    assert health["accepted_events"] == 5
    assert health["rejected_events"] == 1
    assert health["rejection_rate"] == 1 / 6
    assert (health["late_batches"], health["sessions_with_missing_batches"]) == (1, 1)
    assert health["reasons"] == [{"reason": "invalid_tool", "count": 1}]


async def test_stats_reject_invalid_days(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    for route in STATS:
        for days in (0, 181):
            response = await client.get(f"/v1/stats/{route}?days={days}", headers=admin_headers)
            assert response.status_code == 422
            assert response.json()["detail"][0]["loc"] == ["query", "days"]


@pytest.mark.parametrize("cookie_secure", [True, False])
async def test_session_cookie_flow(
    app: FastAPI, admin_token: str, cookie_secure: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.settings, "cookie_secure", cookie_secure)
    scheme = "https" if cookie_secure else "http"
    async with AsyncClient(transport=ASGITransport(app=app), base_url=f"{scheme}://test") as client:
        login = await client.post(SESSION, json={"token": admin_token})
        assert login.status_code == 200
        assert login.json() == {"authenticated": True}
        cookie = login.headers["set-cookie"].lower()
        assert {"httponly", "samesite=lax", "path=/", f"max-age={SESSION_SECONDS}"} <= {
            attribute.strip() for attribute in cookie.split(";")[1:]
        }
        assert ("; secure" in cookie) is cookie_secure
        assert admin_token not in login.headers["set-cookie"]

        me = await client.get(ME)
        assert me.status_code == 200
        assert me.json() == {"authenticated": True}
        overview = await client.get("/v1/stats/overview")
        assert overview.status_code == 200
        assert len(overview.json()["daily"]) == 30
        logout = await client.delete(SESSION)
        assert logout.status_code == 204
        assert not logout.content
        assert "Max-Age=0" in logout.headers["set-cookie"]
        assert (await client.get(ME)).status_code == 401


async def test_session_rejects_bad_cookies_and_token_rotation(
    app: FastAPI, client: AsyncClient, admin_token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    login = await client.post(SESSION, json={"token": admin_token})
    cookie = login.cookies[SESSION_COOKIE]
    client.cookies.clear()
    expiry, signature = cookie.split(".")
    edited_signature = ("0" if signature[0] != "0" else "1") + signature[1:]
    for value in (
        f"{expiry}.{edited_signature}",
        "garbage",
        f"{expiry}.é",
        f"{'9' * 64}.{signature}",
    ):
        cookie_header = {b"cookie": f"{SESSION_COOKIE}={value}".encode("latin-1")}
        assert (await client.get(ME, headers=cookie_header)).status_code == 401

    cookie_header = {"Cookie": f"{SESSION_COOKIE}={cookie}"}
    assert (await client.get(ME, headers=cookie_header)).status_code == 200
    with monkeypatch.context() as expired:
        expired.setattr("plott_telemetry.auth.time", lambda: int(expiry))
        assert (await client.get(ME, headers=cookie_header)).status_code == 401

    monkeypatch.setattr(app.state.settings, "admin_api_token", secrets.token_urlsafe(32))
    assert (await client.get(ME, headers=cookie_header)).status_code == 401


@pytest.mark.parametrize(
    "origin", ["*", "null", "https://*.plott.dev", "https://stats.plott.dev/ui"]
)
def test_cors_requires_explicit_origins(origin: str) -> None:
    with pytest.raises(ValidationError, match="explicit HTTP"):
        Settings(cors_origins=[origin])


async def test_cors_allows_configured_origin_only(database_url: str, admin_token: str) -> None:
    origin = "https://stats.plott.dev"
    app = create_app(
        Settings(database_url=database_url, admin_api_token=admin_token, cors_origins=[origin])
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as client:
        headers = {
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }
        preflight = await client.options(SESSION, headers=headers)
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin
        assert preflight.headers["access-control-allow-credentials"] == "true"

        denied = await client.options(SESSION, headers=headers | {"Origin": "https://other.test"})
        assert denied.status_code == 400
        assert "access-control-allow-origin" not in denied.headers
