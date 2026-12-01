# Plott Telemetry Ingestion Contract (v1)

This specification mirrors the approved contract in `plott/docs/telemetry.md` (2026-12-01).

## Core Privacy Principle

Only anonymous usage events and counts are collected. Document content, file paths, file names, node IDs, tool arguments, prompts, free-form error messages, environment variables, and logs are **never** collected.

- The endpoint **never** stores or logs IP addresses, `User-Agent`, `X-Forwarded-For`, `CF-Connecting-IP`, or arbitrary request headers.
- Every received event is timestamped on the server and **rounded down to the UTC hour** (`YYYY-MM-DDTHH:00:00Z`).
- Retention: **12 months** for raw events; **indefinite** for aggregated rollups.

## Endpoint & Transport

- Route: `POST /v1/events`
- Content-Type: `application/json`
- Maximum payload size: **16 KiB** (`16384` bytes). Larger bodies are rejected with `413` or `400` before JSON parsing.
- Maximum events per batch: **200**. Envelopes with more than 200 events (or empty / non-list `events`) are rejected with `400`.
- Responses:
  - `204 No Content` when the envelope is valid (even if individual events inside the batch were invalid and discarded).
  - `400 Bad Request` when the JSON is malformed, `schema` is unknown (anything other than `1`), required envelope fields are invalid, or batch limits are exceeded.

## Envelope (schema v1)

```json
{
  "schema": 1,
  "installId": "6f1c... (64 lowercase hex chars, 32 random bytes)",
  "sessionId": "a93e... (64 lowercase hex chars, 32 random bytes)",
  "context": {
    "plott": "0.1.0",
    "node": "24.22",
    "os": "darwin",
    "arch": "arm64",
    "ci": false,
    "mcpClient": "claude-code",
    "mcpClientVersion": "2.1"
  },
  "events": [
    { "type": "session.start", "surface": "mcp" },
    { "type": "mcp.tool", "tool": "batch_design", "ok": true, "count": 12 },
    { "type": "mcp.tool", "tool": "get_screenshot", "ok": false, "error": "document_not_open", "count": 1 },
    { "type": "cli.command", "command": "export", "ok": true }
  ]
}
```

### Envelope & Context Validation

- `schema`: must equal `1`.
- `installId`: 64-character hex string (32 random bytes).
- `sessionId`: 64-character hex string (32 random bytes).
- `context`:
  - `plott`: bounded semver-like string (e.g. `0.1.0`, `0.1.0-beta.1`, max 32 chars, strict regex — never arbitrary free text).
  - `node`: `major.minor` (e.g. `24.22`, strict regex `^\d{1,3}\.\d{1,3}$`).
  - `os`: closed Node `process.platform` list (`darwin`, `linux`, `win32`, `freebsd`, `openbsd`, `sunos`, `aix`, `android`, `other` — unknown values normalize to `"other"` or reject; normalizing unknown context strings outside closed sets to `"other"` preserves compatibility).
  - `arch`: closed Node `process.arch` list (`arm64`, `x64`, `ia32`, `arm`, `ppc64`, `s390x`, `riscv64`, `mips`, `mipsel`, `loong64`, `other`).
  - `ci`: boolean.
  - `mcpClient`: optional; when present, closed list below (unknown values normalize to `"other"` or reject — per contract, server allowlist updates before client).
  - `mcpClientVersion`: optional; when present, `major.minor` (`^\d{1,4}\.\d{1,4}$`), otherwise omitted/ignored.

## Events

| `type` | Fields | Notes |
| --- | --- | --- |
| `session.start` | `surface`: `"mcp"` \| `"cli"` | Once per process on first batch. |
| `mcp.tool` | `tool`, `ok` (bool), `error` (required when `ok` is `false`, omitted/null when `ok` is `true`), `count` (int >= 1, bounded e.g. <= 100000) | Aggregated per `(tool, ok, error)`. |
| `cli.command` | `command`, `ok` (bool) | Emitted on command exit. |

## Closed Allowlists (v1)

- **`tool`:** `batch_design`, `batch_get`, `check_document`, `close_document`, `create_document`, `export_document`, `get_editor_state`, `get_layout`, `get_screenshot`, `get_selection`, `get_variables`, `import_document`, `list_components`, `list_fonts`, `open_document`, `read_guide`, `save_document`, `other`.
- **`command`:** `mcp`, `open`, `new`, `import`, `boards`, `export`, `check`, `telemetry`, `other`.
- **`error`:** `document_not_open`, `incompatible_server`, `file_exists`, `file_missing`, `not_owned`, `unsaved_changes`, `invalid_arguments`, `batch_rejected`, `other`.
- **`mcpClient`:** `claude-code`, `claude-desktop`, `codex`, `cursor`, `vscode`, `windsurf`, `gemini-cli`, `other`.
- **`surface`:** `mcp`, `cli`.

## Schema Evolution & Partial Validation

1. New enum values are added to the server before shipping to clients.
2. **Per-event validation:** once the envelope is valid, each item in `events` is validated independently. Invalid events are **discarded and counted** (in `ingest_rejections`, without storing raw invalid payloads), and all valid events in the same batch are persisted. The response is still `204`.
3. Breaking field removals or semantic changes require `schema: 2`. Optional fields or new enum values keep `schema: 1`.
