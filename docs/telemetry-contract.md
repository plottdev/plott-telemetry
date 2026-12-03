# Plott Telemetry Ingestion Contract (v1)

This specification is the server refinement of the approved client/server contract in `plott/docs/telemetry.md` (2026-12-01).

Server-side refinements added beyond `plott/docs/telemetry.md`:
- Explicit `413 Payload Too Large` status for bodies exceeding 16 KiB (`16384` bytes).
- Strict regex bounds for `plott`, `node`, `mcpClientVersion`, and 64-char hex IDs (stored lowercase).
- Explicit closed `os` and `arch` allowlists (normalizing unknown non-empty strings to `"other"`).
- Upper bound on `mcp.tool.count` (`1 <= count <= 100000`).
- Closed list of bounded `ingest_rejections` reason codes for both envelope-level and per-event rejections.

## Core Privacy Principle

Only anonymous usage events and counts are collected. Document content, file paths, file names, node IDs, tool arguments, prompts, free-form error messages, environment variables, and logs are **never** collected.

- The endpoint **never** stores or logs IP addresses, `User-Agent`, `X-Forwarded-For`, `CF-Connecting-IP`, or arbitrary request headers.
- Every received event is timestamped on the server and **rounded down to the UTC hour** (`YYYY-MM-DDTHH:00:00Z`).
- Retention: **12 months** (365 UTC days) for raw events and batch records; **indefinite** for aggregated daily rollups and daily and monthly active counts.

## Endpoint & Transport

- Route: `POST /v1/events`
- Content-Type: `application/json` (charset parameter allowed, e.g. `application/json; charset=utf-8`; other content types return `400`).
- Maximum payload size: **16 KiB (`16384` bytes)** enforced while reading raw bytes before JSON decoding. Bodies of `16385` bytes or larger are rejected with `413`.
- Maximum events per batch: **200** (`1 <= len(events) <= 200`). Empty lists, non-lists, or `> 200` events are rejected with `400`.
- Responses:
  - `204 No Content` when the envelope is valid (even if individual events inside the batch were invalid and discarded, or the batch was already stored).
  - `413 Payload Too Large` when the raw request body exceeds `16384` bytes.
  - `400 Bad Request` when content-type is wrong, JSON is malformed, `schema` is not `1`, required envelope/context fields are invalid, or `events` length is outside `1..200`.

## Envelope (schema v1)

```json
{
  "schema": 1,
  "installId": "6f1c... (64 hex chars, 32 random bytes)",
  "sessionId": "a93e... (64 hex chars, 32 random bytes)",
  "batchId": "c41b... (64 hex chars, 32 random bytes)",
  "seq": 0,
  "ageHours": 0,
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

### Unknown Fields Rule (Forward Compatibility)

Unknown keys in the envelope, `context`, and individual event objects are **silently ignored and never stored** (never rejected). This guarantees forward compatibility under schema v1 when future clients add optional fields (e.g. memory bands).

### Envelope & Context Validation

- `schema`: strict integer equal to `1` (reject booleans like `true`).
- `installId`: 64-character hex string (`^[0-9a-fA-F]{64}$`), normalized to lowercase.
- `sessionId`: 64-character hex string (`^[0-9a-fA-F]{64}$`), normalized to lowercase.
- `batchId`: optional; 64-character hex string (`^[0-9a-fA-F]{64}$`), normalized to lowercase. When the key is present with any other value, including `null`, the envelope fails `400` with `invalid_envelope`. When omitted, the batch is stored without deduplication.
- `seq`: optional; strict integer `0 <= seq <= 1000000` (rejecting bools and floats) giving the position of the batch within its session. Any other value is treated as omitted. Stored only when `batchId` is present.
- `ageHours`: optional; strict integer `0 <= ageHours <= 168` (rejecting bools and floats) giving how long the batch waited on the client before this delivery. Any other value is treated as omitted. Stored only when `batchId` is present.
- `context`: JSON object with:
  - `plott`: string matching `^\d{1,3}\.\d{1,3}\.\d{1,3}(?:-[0-9A-Za-z.-]{1,16})?(?:\+[0-9A-Za-z.-]{1,16})?$`; strip optional `+build` metadata if present, max 32 chars stored (non-matching string normalizes to `"other"`; non-string fails `400`).
  - `node`: string matching `^\d{1,3}\.\d{1,3}$` (non-matching string normalizes to `"other"`; non-string fails `400`).
  - `os`: non-empty string in `OS_NAMES`; any other non-empty string normalizes to `"other"`; non-string or empty string fails `400`.
  - `arch`: non-empty string in `ARCH_NAMES`; any other non-empty string normalizes to `"other"`; non-string or empty string fails `400`.
  - `ci`: strict boolean (reject strings/numbers).
  - `mcpClient`: optional; when omitted or `null`, stored as `NULL`; when a non-empty string in `MCP_CLIENTS`, stored as-is; any other non-empty string normalizes to `"other"`; non-string fails `400`.
  - `mcpClientVersion`: optional; when a string matching `^\d{1,4}\.\d{1,4}$`, stored as-is; otherwise omitted (`NULL`).

### Delivery & Deduplication

Clients deliver each batch at least once and may deliver it hours late. Events are still bucketed by the UTC hour in which the server receives them, never by a client clock.

The server records every accepted `batchId` with its `sessionId`, `seq`, `ageHours`, and received hour, in the same transaction as the events of the batch. A batch whose events are all invalid is recorded too. When a `batchId` arrives again, the server stores no events and no per-event rejections, counts one `duplicate_batch`, and answers `204` so the client stops re-sending. A re-send means the first delivery worked, so the stats report these as `duplicate_batches`, apart from the rejections and outside the rejection rate. Batch records expire with the raw events, after which a re-sent `batchId` would be stored again.

## Events

| `type` | Fields | Notes |
| --- | --- | --- |
| `session.start` | `surface`: `"mcp"` \| `"cli"` | Once per process on first batch. |
| `mcp.tool` | `tool`, `ok` (strict bool), `error` (required in `ERRORS` when `ok` is `false`; must be omitted or `null` when `ok` is `true`), `count` (strict int `1 <= count <= 100000`, rejecting bools and floats) | Aggregated per `(tool, ok, error)`. |
| `cli.command` | `command`, `ok` (strict bool) | Emitted on command exit. |
| `session.end` | `reason` (required in `END_REASONS`) | Once per process, when it knows why it is ending. |

## Closed Allowlists (v1)

- **`tool`:** `batch_design`, `batch_get`, `check_document`, `close_document`, `create_document`, `export_document`, `get_editor_state`, `get_layout`, `get_screenshot`, `get_selection`, `get_variables`, `import_document`, `list_components`, `list_fonts`, `open_document`, `read_guide`, `save_document`, `other`.
- **`command`:** `mcp`, `open`, `new`, `import`, `boards`, `export`, `check`, `telemetry`, `other`.
- **`error`:** `document_not_open`, `incompatible_server`, `file_exists`, `file_missing`, `not_owned`, `unsaved_changes`, `invalid_arguments`, `batch_rejected`, `other`.
- **`mcpClient`:** `claude-code`, `claude-desktop`, `codex`, `cursor`, `vscode`, `windsurf`, `gemini-cli`, `opencode`, `antigravity`, `openbot`, `other`.
- **`surface`:** `mcp`, `cli`.
- **`reason`:** `stdin`, `sigint`, `sigterm`, `sighup`, `parent_gone`, `error`, `other`.
- **`os`:** `darwin`, `linux`, `win32`, `freebsd`, `openbsd`, `sunos`, `aix`, `android`, `other`.
- **`arch`:** `arm64`, `x64`, `ia32`, `arm`, `ppc`, `ppc64`, `s390`, `s390x`, `riscv64`, `mips`, `mipsel`, `loong64`, `other`.

## Rejection Reasons (Closed List)

All rejections are counted in `ingest_rejections` bucketed by `(received_hour, reason)` without storing any raw rejected payload:

- **Envelope-level (counted before returning `400` or `413`):**
  `invalid_content_type`, `too_large`, `malformed_json`, `unknown_schema`, `invalid_envelope`, `too_many_events`.
- **Not a rejection, counted in the same table (once per re-sent batch; nothing is stored and `204` is returned):**
  `duplicate_batch`.
- **Per-event (discarded & counted; valid events in the same batch are still stored and `204` is returned):**
  `not_an_object`, `unknown_type`, `invalid_surface`, `invalid_tool`, `invalid_command`, `invalid_ok`, `invalid_error`, `invalid_count`, `invalid_reason`.

## Schema Evolution & Partial Validation

1. New enum values are added to the server before shipping to clients.
2. **Per-event validation:** once the envelope is valid, each item in `events` is validated independently. Invalid events are discarded and counted in `ingest_rejections`, and all valid events in the same batch are persisted. The response is still `204`.
3. Breaking field removals or semantic changes require `schema: 2`. Optional fields or new enum values keep `schema: 1`.
