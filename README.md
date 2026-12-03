# Plott Telemetry

Plott Telemetry is the open-source telemetry receiver and private analytics dashboard for Plott. It tracks adoption, command usage, and MCP tool outcomes. Operators can read the same analytics through the dashboard, authenticated REST endpoints, or read-only MCP tools.

```mermaid
flowchart LR
    Plott[Plott CLI and MCP] -->|POST /v1/events| API[FastAPI]
    Browser[Admin browser] --> Dashboard[React dashboard]
    Dashboard -->|Session cookie| API
    Agent[MCP client] -->|Bearer token| API
    API --> DB[(PostgreSQL 17)]
    Rollup[Daily rollup and retention job] --> DB
```

The Python 3.13 API uses uv, Pydantic, async SQLAlchemy with psycopg, Alembic migrations, and the official Python MCP SDK. The React 19 dashboard uses strict TypeScript, Vite, pnpm, TanStack Router and Query, Tailwind CSS, and Observable Plot. Its API types are generated from the FastAPI OpenAPI schema.

## Privacy and access

The receiver accepts a bounded, allowlisted v1 envelope. It discards unknown fields, counts invalid events without keeping their payloads, and rounds accepted timestamps down to the UTC hour. It never stores or logs client IPs, user agents, forwarded IPs, or arbitrary request headers. Raw events and batch records expire after 365 UTC days. Daily rollups and daily and monthly active counts contain aggregates only and are retained indefinitely. See the [telemetry contract](docs/telemetry-contract.md).

The public routes accept telemetry and report health. Stats require an admin Bearer token or signed HttpOnly session cookie. MCP requires a Bearer token. An empty admin token disables admin access.

## Run locally

Install Docker with the Compose plugin. From the repository root, copy the local settings and generate a token.

```sh
cp .env.example .env
chmod 600 .env
openssl rand -hex 32
```

Put the generated value in `ADMIN_API_TOKEN` in `.env`, then build the stack and initialize the database.

```sh
docker compose up -d --build
docker compose exec api alembic upgrade head
docker compose exec api plott-telemetry seed
```

Use `seed` on a fresh local database to populate the dashboard with synthetic activity. Open [http://localhost:8080](http://localhost:8080) and enter the token. The API listens at [http://localhost:8000](http://localhost:8000). Set `WEB_PORT`, `API_PORT`, or `POSTGRES_PORT` in `.env` to change the loopback ports. Use `docker compose down` to stop the stack and keep its database volume.

### Send a real Plott event

From a Plott source checkout with its dependencies installed, build the CLI and run a command with a temporary Plott home and the local receiver URL. The temporary home gives the test a separate install ID.

```sh
node --run build
export PLOTT_HOME="$(mktemp -d)"
export PLOTT_TELEMETRY_URL=http://localhost:8000/v1/events
node packages/cli/dist/cli/main.js new "$PLOTT_HOME/design.plott"
```

Refresh the dashboard to see the CLI run. Use the same endpoint override in the Plott process environment when testing Plott's own MCP telemetry.

## Connect an MCP client

The deployed Streamable HTTP endpoint is `https://telemetry.plott.dev/mcp`. For clients running on the same machine as Docker, use `http://localhost:8000/mcp` and your local token. The server offers `get_overview`, `get_mcp_tool_health`, `get_cli_usage`, `get_sessions`, `get_adoption_breakdown`, and `get_ingest_health`.

### Claude Code

Set `PLOTT_TELEMETRY_ADMIN_TOKEN` in the environment that launches Claude Code. Add this server to the working project's `.mcp.json`, then check the connection with `/mcp`. Keep the token in the environment. [Claude Code MCP configuration](https://code.claude.com/docs/en/mcp#environment-variable-expansion-in-mcp-json)

```json
{
  "mcpServers": {
    "plott-telemetry": {
      "type": "http",
      "url": "https://telemetry.plott.dev/mcp",
      "headers": {
        "Authorization": "Bearer ${PLOTT_TELEMETRY_ADMIN_TOKEN}"
      }
    }
  }
}
```

### Claude Desktop

In **Customize → Connectors**, add a custom web connector for `https://telemetry.plott.dev/mcp`. Select **No sign-in** and add a required `Authorization` request header with the value `Bearer YOUR_ADMIN_API_TOKEN`. Use a private connector because everyone with access to a shared connector uses its credential. The web connector requires public HTTPS and access to Claude's request-header feature. [Claude connector authentication](https://claude.com/docs/connectors/custom/add-unlisted#authenticate-with-request-headers)

For a local connection or an account without request headers, use the `mcp-remote` stdio bridge with Node.js. In Claude Desktop, open **Settings → Developer → Edit Config** and add the entry below to `claude_desktop_config.json`. Set the absolute path to a private file containing one line, `Authorization: Bearer YOUR_ADMIN_API_TOKEN`. Restrict the file to your user and restart Claude Desktop. For loopback, use `http://localhost:8000/mcp`. [Bridge documentation](https://github.com/punkpeye/mcp-remote#custom-headers)

```json
{
  "mcpServers": {
    "plott-telemetry": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote@0.17.2",
        "https://telemetry.plott.dev/mcp",
        "--transport",
        "http-only",
        "--header-file",
        "/absolute/path/to/telemetry-headers.txt"
      ]
    }
  }
}
```

### Codex CLI

Set `PLOTT_TELEMETRY_ADMIN_TOKEN` in the environment that launches Codex. Register the server and confirm it is connected with `/mcp`.

```sh
codex mcp add plott-telemetry --url https://telemetry.plott.dev/mcp \
  --bearer-token-env-var PLOTT_TELEMETRY_ADMIN_TOKEN
```

## Verify and deploy

With uv, Python 3.13, Node.js 24, and the pnpm version in `web/package.json` available, run the workspace checks and the isolated Docker smoke test.

```sh
(cd api && uv sync --frozen)
pnpm --dir web install --frozen-lockfile
./scripts/check.sh
./scripts/smoke-docker.sh
```

The workspace checks use the PostgreSQL 17 test service. The smoke test exercises real HTTP ingestion, authenticated REST and MCP, the nginx dashboard, and container log privacy. It removes its containers and database volume on exit.

Follow the [deployment guide](docs/deployment.md) to publish on GitHub and deploy with Coolify and Cloudflare. See [LICENSE](LICENSE) for license terms.
