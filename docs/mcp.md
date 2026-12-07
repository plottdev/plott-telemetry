# MCP server

Plott Telemetry exposes its analytics as six read-only tools on a remote [Model Context Protocol](https://modelcontextprotocol.io/) server at `/mcp`. An agent can answer "which MCP clients are people on?" or "did the last release raise tool failures?" without opening the dashboard. In production the endpoint is `https://telemetry.plott.dev/mcp`. Locally it is `http://localhost:8000/mcp`.

## How it works

- **Transport.** The server uses the official MCP Python SDK (`FastMCP`) over Streamable HTTP in stateless mode with plain JSON responses. Every request stands alone, so there are no sessions to keep alive and the API needs no sticky routing or WebSocket support.
- **Mounting.** It runs inside the FastAPI app (`api/src/plott_telemetry/mcp/server.py`), on the same process, port, and database pool as the REST API.
- **Authentication.** An ASGI wrapper checks the `Authorization: Bearer` header before any request reaches the SDK. The token is the deployment's `ADMIN_API_TOKEN`, compared in constant time, and a missing or wrong token gets `401`. If `ADMIN_API_TOKEN` is empty, the API refuses to start.
- **One query layer.** Each tool calls the same function in `api/src/plott_telemetry/analytics/` as the matching REST endpoint, so the dashboard and an agent always report the same numbers.
- **Read-only.** Every tool is annotated `readOnlyHint: true` and `openWorldHint: false`. Nothing an agent calls can change data or reach other systems.
- **Typed results.** Tools return Pydantic models, so clients receive structured content with a JSON schema as well as text.
- **Privacy.** Results contain aggregate counts only, never install IDs, session IDs, IP addresses, or user agents. Request logs record `POST /mcp`, the status, and the duration, and nothing about the tool or its arguments.

## Tools

Every tool takes one optional argument, `days`: whole UTC days ending today, from `1` to `180`. Within that window the server counts distinct installs and sessions exactly from raw events.

| Tool | Default `days` | Returns |
| --- | --- | --- |
| `get_overview` | 7 | `current` and `previous` totals for the period and the one before it (connected and active installs, connected and active sessions, MCP calls, errors, error rate, CLI commands; active means at least one MCP tool call or CLI command), plus a `daily` series |
| `get_mcp_tool_health` | 7 | Per MCP tool: total, successful, and failed calls, error rate, and counts by error code |
| `get_cli_usage` | 7 | Per CLI command: total, successful, and failed runs, and success rate |
| `get_sessions` | 7 | Per MCP client: connected, active, and ended sessions, and counts by end reason |
| `get_adoption_breakdown` | 30 | Unique installs and event counts by Plott version, MCP client, operating system, architecture, Node.js version, and CI use |
| `get_ingest_health` | 7 | Accepted and rejected events, rejection rate and reasons, duplicate and late batches, sessions with missing batches, and a daily series |

The fields map one to one to the schemas in `api/src/plott_telemetry/stats/schemas.py`.

## Connect a client

Use any MCP client that supports Streamable HTTP with a custom header. Keep the admin token in a password manager and expose it to the client through an environment variable, here `PLOTT_TELEMETRY_TOKEN`, so it stays out of configuration files and shell history. The token also opens the dashboard, so treat it like a password.

### Claude Code

Add the server for every project in your user configuration:

```sh
claude mcp add --transport http --scope user \
  plott-telemetry https://telemetry.plott.dev/mcp \
  --header "Authorization: Bearer $PLOTT_TELEMETRY_TOKEN"
```

This stores the expanded token in `~/.claude.json`. To keep it out of the file, add the server to a project's `.mcp.json` with a variable reference instead. Claude Code expands it when the server starts.

```json
{
  "mcpServers": {
    "plott-telemetry": {
      "type": "http",
      "url": "https://telemetry.plott.dev/mcp",
      "headers": { "Authorization": "Bearer ${PLOTT_TELEMETRY_TOKEN}" }
    }
  }
}
```

Run `/mcp` in a session to confirm the server is connected and lists six tools. Claude Code deliberately leaves its own credential variables, such as `ANTHROPIC_API_KEY`, empty in remote headers, so use a variable name of your own. [Claude Code MCP docs](https://code.claude.com/docs/en/mcp)

### Cursor

In `~/.cursor/mcp.json` or a project's `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "plott-telemetry": {
      "url": "https://telemetry.plott.dev/mcp",
      "headers": { "Authorization": "Bearer ${env:PLOTT_TELEMETRY_TOKEN}" }
    }
  }
}
```

[Cursor MCP docs](https://cursor.com/docs/mcp)

### Hermes Agent

Put the token in `~/.hermes/.env`, where Hermes keeps secrets, as `PLOTT_TELEMETRY_TOKEN=<token>`. Then add the server to `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  plott-telemetry:
    url: "https://telemetry.plott.dev/mcp"
    headers:
      Authorization: "Bearer ${PLOTT_TELEMETRY_TOKEN}"
```

Hermes resolves the reference when it connects and refuses to connect if the variable is unset. Run `hermes mcp test plott-telemetry` to connect and list the six tools, or `/reload mcp` in a running session after editing the file. [Hermes Agent MCP docs](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp)

### Claude Desktop and claude.ai

Add a custom connector with the URL `https://telemetry.plott.dev/mcp`. For authentication, send the token in the `Authorization` header: choose the Bearer option, which adds the `Bearer` prefix, or type `Bearer <token>` in full when the header is sent as entered. Authentication settings cannot be changed after the connector is saved, so remove and add it again after a token rotation. On Team and Enterprise plans everyone in the organization shares the connector's credential. [Claude connector docs](https://claude.com/docs/connectors/custom/add-unlisted)

## Call it without a client

The protocol is JSON-RPC 2.0 over `POST`. In stateless mode a tool call needs no `initialize` handshake first. The `Accept` header must include `application/json`. Clients usually send `text/event-stream` as well, and this server answers with plain JSON either way.

```sh
curl -sS https://telemetry.plott.dev/mcp \
  -H "Authorization: Bearer $PLOTT_TELEMETRY_TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_overview","arguments":{"days":30}}}'
```

Use `"method":"tools/list"` with empty `params` to list the tools and their input and output schemas.

## Troubleshooting

| Symptom | Cause |
| --- | --- |
| `401` | The token is missing, mistyped, or from before a rotation. Rotating `ADMIN_API_TOKEN` invalidates every client at once. |
| `400 Invalid Content-Type header` | The request body is not sent as `application/json`. |
| `406 Not Acceptable` | The `Accept` header does not include `application/json`. |
| A tool error about `days` | `days` is outside `1..180` or not an integer. |
| `530` with Cloudflare error `1033` | The Cloudflare Tunnel has no connector, so the API is down or `cloudflared` stopped. See [deployment.md](deployment.md). |
