# AGENTS.md

`plott-telemetry` is the open-source, privacy-first telemetry receiver, analytics API, authenticated MCP server, and React dashboard for **Plott**.

## Engineering Style (Ponytail — Full)

Follow lazy-senior-dev discipline on every change: **the smallest complete change that fully solves the task**.

- **No bloat or speculative code:** no extra abstractions, generic wrappers, config flags, indirection layers, or "for later" code nobody asked for.
- **Prefer the platform and installed libraries first:** standard library, FastAPI/Pydantic/SQLAlchemy/Postgres built-ins, and existing helpers before adding any dependency. Never add a dependency for a few lines of code.
- **Never cut:** validation at trust boundaries, privacy guarantees (zero IP / zero PII), error handling that prevents data loss, authentication/security, accessibility, or tests for non-trivial logic.
- **Comment only the *why*** the code cannot show, in one line. Document intentional limits as `# shortcut: <limit>, <when to upgrade>` (or `// shortcut: ...`).
- **Keep code clean and readable:** short, clear functions; no clever one-liners that require decoding; delete unused code rather than leaving it around.

## Repository Layout

- `api/` — Python 3.13+ backend managed with `uv`:
  - `src/plott_telemetry/config.py` — environment settings (`pydantic-settings`).
  - `src/plott_telemetry/auth.py` — Bearer token auth (for MCP & API clients) and signed `HttpOnly` session cookie auth (for the browser dashboard).
  - `src/plott_telemetry/db/` — async SQLAlchemy 2.0 (`psycopg` v3), models, Alembic migrations (`migrations/`).
  - `src/plott_telemetry/ingest/` — public `POST /v1/events` endpoint enforcing `docs/telemetry-contract.md` (16 KiB limit, max 200 events, per-event partial validation, closed allowlists, UTC hour rounding).
  - `src/plott_telemetry/analytics/` — shared SQL query layer + daily rollup & 12-month raw-event retention job.
  - `src/plott_telemetry/stats/` — authenticated `GET /v1/stats/*` REST endpoints driving the OpenAPI schema.
  - `src/plott_telemetry/mcp/` — authenticated MCP server (`FastMCP` / official `mcp` SDK) mounted at `/mcp` inside the FastAPI app, calling `analytics/` directly.
  - `src/plott_telemetry/cli.py` — CLI entrypoints (`seed`, `rollup`, `export-openapi`).
  - `tests/` — `pytest` integration tests against a real PostgreSQL 17 instance (never SQLite fakes for DB behavior).
- `web/` — React 19 + TypeScript strict + Vite frontend managed with `pnpm`:
  - TanStack Router (type-safe search params for dashboard filters) + TanStack Query.
  - OpenAPI-generated TypeScript types (`openapi-typescript` + `openapi-fetch`) kept strictly in sync with `api/` OpenAPI output.
  - Tailwind CSS + minimal shadcn/ui primitives + **Observable Plot** (`@observablehq/plot`) encapsulated cleanly in `src/components/charts/` so visual style stays consistent and replaceable.
- `scripts/` — verification and smoke test scripts (`check.sh`, `sync-openapi.sh`, `smoke-docker.sh`).
- `docs/` — contract (`telemetry-contract.md`), architecture, and production deployment guide (VPS + Coolify + Cloudflare + R2 backups).

## Privacy & Security Invariants

1. **Zero IP / Zero PII:** Never persist or log client IP addresses, `X-Forwarded-For`, `CF-Connecting-IP`, `User-Agent`, or arbitrary request headers. Disable Uvicorn's default access log (`--no-access-log`) and emit structured request logs containing only method, path, status code, and duration.
2. **Closed Allowlists & Bounded Payloads:** Reject bodies > 16 KiB before full JSON parsing; enforce `<= 200` events per batch; discard and count invalid events per-event without storing rejected raw payloads.
3. **UTC Hour Rounding:** Always truncate `received_at` to the UTC hour (`date_trunc('hour', ...)` / `minute=0, second=0, microsecond=0`) before inserting into `raw_events`.
4. **Auth Separation:** Only `POST /v1/events` and `GET /healthz` are public. All `/v1/stats/*` endpoints and `/mcp` require valid admin authentication (constant-time token comparison via `hmac.compare_digest`, or signed `HttpOnly` cookie for browser sessions). Never commit secrets; configure via environment variables.

## Conventions & Verification

- Code, comments, commit messages, and public docs are in **English**.
- Use **Conventional Commits** (`feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`).
- Never push; there is no remote repository yet.
- Leave the working tree clean (`git status --porcelain` empty) after every completed task.
- Always run `./scripts/check.sh` before committing. It verifies every present workspace (`api`: `ruff check`, `ruff format --check`, `pyright`, `pytest` against real Postgres; `web`: OpenAPI sync check, `pnpm typecheck`, `pnpm lint`, `pnpm build`, and `pnpm test` when present).
