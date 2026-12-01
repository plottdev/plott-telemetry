# Local API

From the repository root, copy `.env.example` to `.env` and start PostgreSQL.

```sh
docker compose up -d --wait postgres
cd api
uv sync --locked
uv run --locked --env-file ../.env alembic upgrade head
uv run --locked --env-file ../.env python -m plott_telemetry.main
```

The local API listens on loopback. Its launcher disables Uvicorn access logs.
When launching with the Uvicorn CLI, pass `--no-access-log --ws none`.

Run `./scripts/check.sh` from the repository root to verify the API against
the disposable PostgreSQL test database. Set `TEST_DATABASE_URL` to point
at that test database if you change `POSTGRES_TEST_PORT`.
