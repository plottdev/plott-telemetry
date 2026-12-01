#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--check" ) ]]; then
  echo "Usage: $0 [--check]" >&2
  exit 2
fi

schema="$(mktemp)"
generated=""
trap 'rm -f -- "$schema" "$generated"' EXIT
(cd api && uv run --locked plott-telemetry export-openapi) > "$schema"

target="$ROOT_DIR/web/src/api/generated.ts"
if [[ ${1:-} == "--check" ]]; then
  generated="$(mktemp)"
  pnpm --dir web exec openapi-typescript "$schema" -o "$generated"
  if ! diff -u "$target" "$generated"; then
    echo "OpenAPI types are out of sync. Run ./scripts/sync-openapi.sh." >&2
    exit 1
  fi
else
  pnpm --dir web exec openapi-typescript "$schema" -o "$target"
fi
