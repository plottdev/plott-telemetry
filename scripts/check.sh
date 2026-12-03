#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ -f "api/pyproject.toml" ]; then
  echo "==> [api] ruff check"
  (cd api && uv run --locked ruff check .)

  echo "==> [api] ruff format --check"
  (cd api && uv run --locked ruff format --check .)

  echo "==> [api] pyright"
  (cd api && uv run --locked pyright)

  if [ -f "docker-compose.yml" ] && grep -q "postgres-test:" docker-compose.yml; then
    echo "==> [api] ensuring postgres-test container is healthy (TCP)"
    # A leftover test database keeps the network alive, so a plain `docker compose down` fails.
    trap 'docker compose --profile test rm -sf postgres-test >/dev/null 2>&1' EXIT
    docker compose --profile test up -d postgres-test >/dev/null
    for _ in $(seq 1 30); do
      if docker compose --profile test exec -T postgres-test pg_isready -h 127.0.0.1 -U postgres -d plott_telemetry_test >/dev/null 2>&1; then
        break
      fi
      sleep 1
    done
    docker compose --profile test exec -T postgres-test pg_isready -h 127.0.0.1 -U postgres -d plott_telemetry_test >/dev/null
  fi

  echo "==> [api] pytest"
  (cd api && uv run --locked pytest)
fi

if [ -f "web/package.json" ]; then
  if [ -x "scripts/sync-openapi.sh" ]; then
    echo "==> [web] OpenAPI drift check"
    ./scripts/sync-openapi.sh --check
  fi

  echo "==> [web] typecheck"
  pnpm --dir web run typecheck

  echo "==> [web] lint"
  pnpm --dir web run lint

  if node -e 'const p = require("./web/package.json"); process.exit(p.scripts && p.scripts.test ? 0 : 1)'; then
    echo "==> [web] test"
    pnpm --dir web run test
  fi

  echo "==> [web] build"
  pnpm --dir web run build
fi

echo "==> All checks passed."
