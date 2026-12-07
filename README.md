# Plott Telemetry

Plott Telemetry is the usage analytics service behind [Plott](https://plott.dev), an agent-driven design canvas. It receives anonymous events from the Plott CLI and MCP server and turns them into answers a maintainer needs: how Plott is being used, which tools fail, and whether the last release changed anything.

Those answers are exposed through an MCP server for agents, a React dashboard for people, and the authenticated REST API behind the dashboard.

```mermaid
flowchart LR
    Plott[Plott CLI and MCP] -->|POST /v1/events| API[FastAPI]
    Browser[Admin browser] --> Dashboard[React dashboard]
    Dashboard -->|Session cookie| API
    Agent[MCP client] -->|Bearer token| API
    API --> DB[(PostgreSQL 17)]
    Rollup[Daily rollup and retention job] --> DB
```

## MCP server

The analytics are available as six read-only MCP tools at `/mcp`, over stateless Streamable HTTP:

| Tool | Returns |
| --- | --- |
| `get_overview` | Usage totals for a period and the period before it |
| `get_mcp_tool_health` | Call counts, failure rates, and error codes by tool |
| `get_cli_usage` | Command runs and success rates |
| `get_sessions` | Connected, active, and ended sessions by MCP client |
| `get_adoption_breakdown` | Installs by version, platform, MCP client, and CI use |
| `get_ingest_health` | Accepted events, rejections by reason, late and missing batches |

Every tool returns typed, structured data, so `/mcp` works for a quick question in an editor and as a building block for automation. You can ask Claude or Codex which MCP clients people are on without opening the dashboard. The same tools can feed a background agent: a scheduled job that posts a weekly adoption summary to a team channel, or a release check that compares `get_mcp_tool_health` before and after a version ships and opens an issue when failure rates climb.

The [MCP guide](docs/mcp.md) covers how the server works, what each tool returns, and how to connect Claude Code, Claude Desktop, Cursor, or Hermes Agent.

## Dashboard

Five pages read from authenticated `GET /v1/stats/*` endpoints, each filtered by a period kept in the URL:

- **Overview** shows active installs and sessions (out of all connected ones), and daily activity against the previous period.
- **MCP Tools** shows call volume, failure rates, and error codes by tool.
- **CLI Commands** shows how often each command runs and how often it succeeds.
- **Environment** breaks installs down by Plott version, MCP client, operating system, architecture, Node.js version, and CI use.
- **Ingest Health** shows accepted and rejected events, rejection reasons, duplicate and late batches, and sessions with missing batches.

## Ingestion

One public endpoint, `POST /v1/events`, accepts batches under a closed [contract](docs/telemetry-contract.md). A body over 16 KiB is rejected before it is parsed. A batch holds up to 200 events, and each event is validated on its own, so one bad event does not cost the rest of the batch. A re-sent batch is stored once.

## Privacy and access

The service is built so that it cannot identify anyone, including by accident.

- It never stores or logs client IPs, user agents, forwarded addresses, or arbitrary request headers. Request logs hold the method, the route template, the status code, and the duration.
- Fields are allowlisted. Unknown fields are dropped, and invalid events are counted without keeping their payloads.
- Timestamps are rounded down to the UTC hour before they are stored.
- Raw events expire after 365 days. Only aggregates are kept longer.

Only the ingestion endpoint and the health check are public. Everything else needs the admin token, as a Bearer header or as a signed `HttpOnly` session cookie in the browser. An empty token disables admin access.

## How it is built

| Layer | Stack |
| --- | --- |
| API | Python 3.13, FastAPI, Pydantic, async SQLAlchemy 2 with psycopg 3, Alembic, the official MCP SDK |
| Dashboard | React 19, strict TypeScript, Vite, TanStack Router and Query, Tailwind CSS, Observable Plot |
| Data | PostgreSQL 17 |
| Tooling | uv, pnpm, Ruff, Pyright, Biome, pytest, Vitest, Docker Compose, GitHub Actions |

- **One query layer.** The REST endpoints and the MCP tools call the same functions in `api/src/plott_telemetry/analytics/`, so the dashboard and an agent cannot disagree about a number.
- **Generated API types.** FastAPI produces the OpenAPI schema, the dashboard's TypeScript client types are generated from it, and CI fails if the two drift.
- **The URL is the dashboard state.** The selected period is a validated TanStack Router search param, so any view can be linked or reloaded. Each page is loaded on demand.
- **Charts behind one module.** Observable Plot is imported only in `web/src/components/charts/`, which keeps the chart style consistent and the library replaceable.
- **Exact counts first.** Distinct installs are counted from raw events for periods up to 180 days. A daily job rolls completed days into aggregates.
- **Tests run against PostgreSQL.** The API test suite runs directly against PostgreSQL 17 rather than an embedded substitute.
- **Privacy is tested.** A Docker smoke test sends real traffic through the built images and asserts that the client IPs, user agent, and raw paths it sent never appear in the API, nginx, or PostgreSQL logs.

## Try it with sample data

You need Docker with the Compose plugin. Create `.env` from the example file and generate an admin token:

```sh
cp .env.example .env
openssl rand -hex 32
```

Put the generated value in `ADMIN_API_TOKEN` in `.env`. Then start the stack, create the schema, and load 45 days of synthetic activity:

```sh
docker compose up -d --build
docker compose exec api alembic upgrade head
docker compose exec api plott-telemetry seed
```

Open [http://localhost:8080](http://localhost:8080) and sign in with the token. To try the MCP tools, point a client at `http://localhost:8000/mcp` with the same token as a Bearer header, as the [MCP guide](docs/mcp.md) shows.

## Development

`./scripts/check.sh` runs the linters, type checkers, tests, and builds for both workspaces. `./scripts/smoke-docker.sh` runs the end-to-end Docker test. The [deployment guide](docs/deployment.md) covers a production setup on a Google Compute Engine VM behind Cloudflare.

## License

[Apache 2.0](LICENSE)
