import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from plott_telemetry.db.models import IngestBatch, IngestRejection, RawEvent

EVENTS_PATH = "/v1/events"
CONTEXT = {
    "plott": "0.1.0",
    "node": "24.22",
    "os": "darwin",
    "arch": "arm64",
    "ci": False,
    "mcpClient": "claude-code",
    "mcpClientVersion": "2.1",
}
SESSION_START = {"type": "session.start", "surface": "mcp"}
MCP_TOOL = {"type": "mcp.tool", "tool": "batch_design", "ok": True, "count": 12}
CLI_COMMAND = {"type": "cli.command", "command": "export", "ok": True}
BATCH_ID = "C3" * 32


def envelope(*events: object, **overrides: object) -> dict[str, object]:
    return {
        "schema": 1,
        "installId": "A1" * 32,
        "sessionId": "B2" * 32,
        "context": CONTEXT,
        "events": list(events) or [SESSION_START],
        **overrides,
    }


async def raw_events(app: FastAPI) -> list[dict[str, object]]:
    engine: AsyncEngine = app.state.engine
    async with engine.connect() as connection:
        result = await connection.execute(select(RawEvent).order_by(RawEvent.id))
        return [dict(row) for row in result.mappings()]


async def ingest_batches(app: FastAPI) -> list[tuple[object, ...]]:
    engine: AsyncEngine = app.state.engine
    async with engine.connect() as connection:
        result = await connection.execute(
            select(
                IngestBatch.batch_id,
                IngestBatch.session_id,
                IngestBatch.seq,
                IngestBatch.age_hours,
                IngestBatch.received_hour,
            )
        )
        return [tuple(row) for row in result]


async def rejection_counts(app: FastAPI) -> dict[tuple[datetime, str], int]:
    engine: AsyncEngine = app.state.engine
    async with engine.connect() as connection:
        result = await connection.execute(
            select(IngestRejection.received_hour, IngestRejection.reason, IngestRejection.count)
        )
        return {(hour, reason): count for hour, reason, count in result.tuples()}


async def assert_rejection(app: FastAPI, reason: str) -> None:
    counts = await rejection_counts(app)
    assert len(counts) == 1
    assert [(key[1], count) for key, count in counts.items()] == [(reason, 1)]
    assert await raw_events(app) == []
    assert await ingest_batches(app) == []


async def test_ingest_full_batch(client: AsyncClient, app: FastAPI) -> None:
    failure = {
        "type": "mcp.tool",
        "tool": "get_screenshot",
        "ok": False,
        "error": "document_not_open",
        "count": 1,
    }
    before = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    response = await client.post(
        EVENTS_PATH,
        json=envelope(SESSION_START, MCP_TOOL, failure, CLI_COMMAND),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    after = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    assert response.status_code == 204
    assert response.content == b""

    rows = await raw_events(app)
    assert len(rows) == 4
    received_hour = rows[0]["received_hour"]
    assert isinstance(received_hour, datetime)
    assert received_hour.utcoffset() == timedelta(0)
    assert received_hour in {before, after}
    defaults = {
        "received_hour": received_hour,
        "schema_version": 1,
        "install_id": "a1" * 32,
        "session_id": "b2" * 32,
        "surface": None,
        "tool": None,
        "command": None,
        "ok": None,
        "error_code": None,
        "count": 1,
        "plott_version": "0.1.0",
        "node_version": "24.22",
        "os": "darwin",
        "arch": "arm64",
        "ci": False,
        "mcp_client": "claude-code",
        "mcp_client_version": "2.1",
    }
    assert rows == [
        {**defaults, "id": 1, "event_type": "session.start", "surface": "mcp"},
        {
            **defaults,
            "id": 2,
            "event_type": "mcp.tool",
            "tool": "batch_design",
            "ok": True,
            "count": 12,
        },
        {
            **defaults,
            "id": 3,
            "event_type": "mcp.tool",
            "tool": "get_screenshot",
            "ok": False,
            "error_code": "document_not_open",
        },
        {**defaults, "id": 4, "event_type": "cli.command", "command": "export", "ok": True},
    ]
    assert await rejection_counts(app) == {}


async def test_partial_batch_updates_hourly_counts(client: AsyncClient, app: FastAPI) -> None:
    invalid_tool = {**MCP_TOOL, "tool": "unlisted"}
    invalid_surface = {**SESSION_START, "surface": "unlisted"}
    batch = envelope(SESSION_START, invalid_tool, invalid_tool, invalid_surface)
    reversed_batch = envelope(invalid_surface, invalid_tool, invalid_tool, SESSION_START)
    now = datetime(2026, 12, 1, 23, 59, 57, 123, tzinfo=UTC)
    with patch("plott_telemetry.ingest.router.datetime") as clock:
        clock.now.return_value = now
        first = await client.post(EVENTS_PATH, json=batch)
        concurrent = await asyncio.gather(
            client.post(EVENTS_PATH, json=batch),
            client.post(EVENTS_PATH, json=reversed_batch),
        )
        clock.now.assert_called_with(UTC)

    assert all(
        response.status_code == 204 and not response.content for response in [first, *concurrent]
    )
    rows = await raw_events(app)
    assert len(rows) == 3
    hour = now.replace(minute=0, second=0, microsecond=0)
    assert all(
        row["event_type"] == "session.start" and row["received_hour"] == hour for row in rows
    )
    assert await rejection_counts(app) == {(hour, "invalid_tool"): 6, (hour, "invalid_surface"): 3}


async def test_resent_batch_is_stored_once(client: AsyncClient, app: FastAPI) -> None:
    batch = envelope(
        SESSION_START, {**MCP_TOOL, "tool": "unlisted"}, batchId=BATCH_ID, seq=3, ageHours=2
    )
    assert (await client.post(EVENTS_PATH, json=batch)).status_code == 204
    rows = await raw_events(app)
    assert [row["event_type"] for row in rows] == ["session.start"]
    hour = rows[0]["received_hour"]

    resent = await asyncio.gather(
        client.post(EVENTS_PATH, json=batch),
        client.post(EVENTS_PATH, json=batch | {"batchId": BATCH_ID.lower()}),
    )
    assert all(response.status_code == 204 and not response.content for response in resent)
    assert await raw_events(app) == rows
    assert await ingest_batches(app) == [(BATCH_ID.lower(), "b2" * 32, 3, 2, hour)]
    assert await rejection_counts(app) == {
        (hour, "invalid_tool"): 1,
        (hour, "duplicate_batch"): 2,
    }


async def test_all_invalid_batch_is_still_recorded(client: AsyncClient, app: FastAPI) -> None:
    batch = envelope({"type": "unlisted"}, batchId=BATCH_ID)
    for _ in range(2):
        assert (await client.post(EVENTS_PATH, json=batch)).status_code == 204
    assert await raw_events(app) == []
    assert [row[:4] for row in await ingest_batches(app)] == [
        (BATCH_ID.lower(), "b2" * 32, None, None)
    ]
    counts = await rejection_counts(app)
    assert sorted((reason, count) for (_, reason), count in counts.items()) == [
        ("duplicate_batch", 1),
        ("unknown_type", 1),
    ]


async def test_batch_without_id_is_not_deduplicated(client: AsyncClient, app: FastAPI) -> None:
    for _ in range(2):
        response = await client.post(EVENTS_PATH, json=envelope(seq=1, ageHours=1))
        assert response.status_code == 204
    assert len(await raw_events(app)) == 2
    assert await ingest_batches(app) == []
    assert await rejection_counts(app) == {}


@pytest.mark.parametrize(
    ("delivery", "stored"),
    [
        ({}, (None, None)),
        ({"seq": 0, "ageHours": 0}, (0, 0)),
        ({"seq": 1_000_000, "ageHours": 168}, (1_000_000, 168)),
        ({"seq": 1_000_001, "ageHours": 169}, (None, None)),
        ({"seq": 12_345_678, "ageHours": 1}, (None, 1)),
        ({"seq": -1, "ageHours": -1}, (None, None)),
        ({"seq": True, "ageHours": False}, (None, None)),
        ({"seq": 1.0, "ageHours": "2"}, (None, None)),
    ],
)
async def test_delivery_fields(
    client: AsyncClient,
    app: FastAPI,
    delivery: dict[str, object],
    stored: tuple[int | None, int | None],
) -> None:
    response = await client.post(EVENTS_PATH, json=envelope(batchId=BATCH_ID, **delivery))
    assert response.status_code == 204
    assert [row[2:4] for row in await ingest_batches(app)] == [stored]
    assert len(await raw_events(app)) == 1
    assert await rejection_counts(app) == {}


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        (None, "not_an_object"),
        ([], "not_an_object"),
        ({}, "unknown_type"),
        ({"type": "other"}, "unknown_type"),
        ({"type": []}, "unknown_type"),
        ({"type": "session.start"}, "invalid_surface"),
        ({**SESSION_START, "surface": []}, "invalid_surface"),
        ({**MCP_TOOL, "tool": "not_a_tool"}, "invalid_tool"),
        ({**MCP_TOOL, "tool": {}}, "invalid_tool"),
        ({**CLI_COMMAND, "command": "not_a_command"}, "invalid_command"),
        ({**CLI_COMMAND, "command": []}, "invalid_command"),
        ({**CLI_COMMAND, "ok": 1}, "invalid_ok"),
        ({**MCP_TOOL, "ok": "true"}, "invalid_ok"),
        ({**MCP_TOOL, "count": 1.0}, "invalid_count"),
        ({**MCP_TOOL, "count": 0}, "invalid_count"),
        ({**MCP_TOOL, "count": 100_001}, "invalid_count"),
        ({**MCP_TOOL, "count": True}, "invalid_count"),
        ({**MCP_TOOL, "count": None}, "invalid_count"),
        ({**MCP_TOOL, "ok": False}, "invalid_error"),
        ({**MCP_TOOL, "ok": False, "error": None}, "invalid_error"),
        ({**MCP_TOOL, "ok": False, "error": "unlisted"}, "invalid_error"),
        ({**MCP_TOOL, "ok": False, "error": []}, "invalid_error"),
        ({**MCP_TOOL, "ok": True, "error": "other"}, "invalid_error"),
        ({"type": "session.end"}, "invalid_reason"),
        ({"type": "session.end", "reason": "unlisted"}, "invalid_reason"),
        ({"type": "session.end", "reason": None}, "invalid_reason"),
        ({"type": "session.end", "reason": ["stdin"]}, "invalid_reason"),
    ],
)
async def test_all_invalid_batch(
    client: AsyncClient, app: FastAPI, event: object, reason: str
) -> None:
    response = await client.post(EVENTS_PATH, json=envelope(event))
    assert response.status_code == 204
    assert response.content == b""
    await assert_rejection(app, reason)


async def test_session_end_stores_its_reason(client: AsyncClient, app: FastAPI) -> None:
    reasons = ["stdin", "sigint", "sigterm", "sighup", "parent_gone", "error", "other"]
    events = [{"type": "session.end", "reason": reason} for reason in reasons]
    assert (await client.post(EVENTS_PATH, json=envelope(*events))).status_code == 204
    rows = await raw_events(app)
    assert [(row["event_type"], row["error_code"]) for row in rows] == [
        ("session.end", reason) for reason in reasons
    ]
    assert all(
        (row["surface"], row["tool"], row["command"], row["ok"], row["count"])
        == (None, None, None, None, 1)
        for row in rows
    )
    assert await rejection_counts(app) == {}


@pytest.mark.parametrize("mcp_client", ["opencode", "antigravity", "openbot"])
async def test_new_mcp_clients_are_stored_by_name(
    client: AsyncClient, app: FastAPI, mcp_client: str
) -> None:
    payload = envelope(context={**CONTEXT, "mcpClient": mcp_client})
    assert (await client.post(EVENTS_PATH, json=payload)).status_code == 204
    (row,) = await raw_events(app)
    assert row["mcp_client"] == mcp_client


@pytest.mark.parametrize(
    ("size", "declared_length", "expected_status"),
    [(16_384, None, 204), (16_385, None, 413), (16_385, "100", 413)],
)
async def test_payload_size_limit(
    client: AsyncClient, app: FastAPI, size: int, declared_length: str | None, expected_status: int
) -> None:
    body = json.dumps(envelope(futureField="é" * 4_000), ensure_ascii=False).encode().ljust(size)
    assert len(body) == size

    async def chunks() -> AsyncIterator[bytes]:
        for offset in range(0, len(body), 4096):
            yield body[offset : offset + 4096]

    headers = {"Content-Type": "application/json"}
    if declared_length is not None:
        headers["Content-Length"] = declared_length
    response = await client.post(EVENTS_PATH, content=chunks(), headers=headers)
    assert response.status_code == expected_status
    if expected_status == 204:
        assert len(await raw_events(app)) == 1
        assert await rejection_counts(app) == {}
    else:
        assert response.json() == {"error": "too_large"}
        await assert_rejection(app, "too_large")


@pytest.mark.parametrize(
    ("size", "reason"), [(200, None), (201, "too_many_events"), (0, "invalid_envelope")]
)
async def test_batch_size_limit(
    client: AsyncClient, app: FastAPI, size: int, reason: str | None
) -> None:
    response = await client.post(EVENTS_PATH, json=envelope(events=[SESSION_START] * size))
    if reason is None:
        assert response.status_code == 204
        assert len(await raw_events(app)) == size
        assert await rejection_counts(app) == {}
    else:
        assert response.status_code == 400
        assert response.json() == {"error": reason}
        await assert_rejection(app, reason)


@pytest.mark.parametrize(
    ("headers", "body", "reason"),
    [
        ({}, b"{}", "invalid_content_type"),
        ({"Content-Type": "text/plain"}, b"{}", "invalid_content_type"),
        ({"Content-Type": "application/json"}, b'{"private-payload": ', "malformed_json"),
        ({"Content-Type": "application/json"}, b'{"private-payload": NaN}', "malformed_json"),
        ({"Content-Type": "application/json"}, b"\xff", "malformed_json"),
        ({"Content-Type": "application/json"}, b"[" * 16_000, "malformed_json"),
    ],
)
async def test_invalid_transport(
    client: AsyncClient, app: FastAPI, headers: dict[str, str], body: bytes, reason: str
) -> None:
    response = await client.post(EVENTS_PATH, content=body, headers=headers)
    assert response.status_code == 400
    assert response.json() == {"error": reason}
    await assert_rejection(app, reason)


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        ([], "invalid_envelope"),
        ({}, "unknown_schema"),
        (envelope(schema=2), "unknown_schema"),
        (envelope(schema=True), "unknown_schema"),
        (envelope(schema=1.0), "unknown_schema"),
        (envelope(schema="1"), "unknown_schema"),
        (envelope(installId="a" * 63), "invalid_envelope"),
        (envelope(sessionId="g" * 64), "invalid_envelope"),
        (envelope(sessionId=123), "invalid_envelope"),
        (envelope(context=None), "invalid_envelope"),
        (envelope(context=[]), "invalid_envelope"),
        (envelope(context={}), "invalid_envelope"),
        (envelope(events={}), "invalid_envelope"),
        (envelope(batchId="c" * 63), "invalid_envelope"),
        (envelope(batchId="g" * 64), "invalid_envelope"),
        (envelope(batchId=None), "invalid_envelope"),
        (envelope(batchId=123), "invalid_envelope"),
    ],
)
async def test_invalid_envelope(
    client: AsyncClient, app: FastAPI, payload: object, reason: str
) -> None:
    response = await client.post(EVENTS_PATH, json=payload)
    assert response.status_code == 400
    assert response.json() == {"error": reason}
    await assert_rejection(app, reason)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ci", "true"),
        ("ci", 0),
        ("plott", 1),
        ("node", None),
        ("os", ""),
        ("os", []),
        ("arch", ""),
        ("arch", 1),
        ("mcpClient", ""),
        ("mcpClient", {}),
    ],
)
async def test_invalid_context(
    client: AsyncClient, app: FastAPI, field: str, value: object
) -> None:
    response = await client.post(EVENTS_PATH, json=envelope(context={**CONTEXT, field: value}))
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_envelope"}
    await assert_rejection(app, "invalid_envelope")


@pytest.mark.parametrize(
    ("context", "expected"),
    [
        (
            {
                "plott": "123.456.789-1234567890123456+private.metadata",
                "node": "24.22.1",
                "os": "unknown-os",
                "arch": "unknown-arch",
                "mcpClient": "unknown-client",
                "mcpClientVersion": "2.1.3",
            },
            {
                "plott_version": "123.456.789-1234567890123456",
                "node_version": "other",
                "os": "other",
                "arch": "other",
                "mcp_client": "other",
                "mcp_client_version": None,
            },
        ),
        (
            {"plott": "private-version", "arch": "ppc", "mcpClient": None, "mcpClientVersion": 2.1},
            {
                "plott_version": "other",
                "arch": "ppc",
                "mcp_client": None,
                "mcp_client_version": None,
            },
        ),
        (
            {"arch": "s390", "mcpClientVersion": "1234.5678"},
            {"arch": "s390", "mcp_client_version": "1234.5678"},
        ),
        (
            {"plott": "١.٢.٣", "node": "२४.२२", "mcpClientVersion": "๒.๑"},
            {"plott_version": "other", "node_version": "other", "mcp_client_version": None},
        ),
    ],
)
async def test_context_normalization(
    client: AsyncClient, app: FastAPI, context: dict[str, object], expected: dict[str, object]
) -> None:
    response = await client.post(
        EVENTS_PATH,
        json=envelope(
            {**MCP_TOOL, "error": None, "count": 100_000}, context={**CONTEXT, **context}
        ),
    )
    assert response.status_code == 204
    (row,) = await raw_events(app)
    assert {key: row[key] for key in expected} == expected
    assert row["count"] == 100_000
    assert row["error_code"] is None
    assert await rejection_counts(app) == {}


async def test_ignored_fields_and_headers_stay_private(
    client: AsyncClient, app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="httpx")
    caplog.set_level(logging.INFO, logger="plott_telemetry.request")
    headers = {
        "X-Forwarded-For": "192.0.2.1",
        "CF-Connecting-IP": "198.51.100.1",
        "User-Agent": "private-user-agent",
        "X-Custom-Header": "private-header-value",
    }
    context = {key: value for key, value in CONTEXT.items() if not key.startswith("mcpClient")}
    payload = envelope(
        {**SESSION_START, "surface": "cli", "document": {"path": "private-event"}},
        context={**context, "environment": "private-context"},
        prompt="private-envelope",
    )
    body = json.dumps(payload)[:-1] + ', "futureNumber": ' + "9" * 4_500 + "}"
    response = await client.post(
        EVENTS_PATH, content=body, headers={**headers, "Content-Type": "application/json"}
    )
    assert response.status_code == 204
    (row,) = await raw_events(app)
    assert row["surface"] == "cli"
    assert row["mcp_client"] is None
    assert row["mcp_client_version"] is None
    assert await rejection_counts(app) == {}

    rejected = await client.post(
        EVENTS_PATH,
        content=b'{"private-malformed": ',
        headers={**headers, "Content-Type": "application/json"},
    )
    assert rejected.status_code == 400
    assert rejected.json() == {"error": "malformed_json"}
    assert await raw_events(app) == [row]
    counts = await rejection_counts(app)
    assert [(reason, count) for (_, reason), count in counts.items()] == [("malformed_json", 1)]

    messages = [record.getMessage() for record in caplog.records]
    assert [json.loads(message)["route"] for message in messages] == [EVENTS_PATH, EVENTS_PATH]
    for private_value in (
        *headers.values(),
        "private-event",
        "private-context",
        "private-envelope",
        "private-malformed",
    ):
        assert all(private_value not in message for message in messages)
        assert private_value not in str(row)
        assert private_value not in str(counts)
