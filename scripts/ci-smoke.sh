#!/usr/bin/env bash
# Disposable CI only: never load live overrides or real workspace volumes.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-salesway-ci}"
[[ "$COMPOSE_PROJECT_NAME" == salesway-ci* ]] || { echo 'CI project name must start with salesway-ci' >&2; exit 1; }
export SALESWAY_API_PORT="${SALESWAY_API_PORT:-8003}"
export SALESWAY_DB_PORT="${SALESWAY_DB_PORT:-15433}"
CI_OVERRIDE="${RUNNER_TEMP:-/tmp}/salesway-ci-override.yml"
cat > "$CI_OVERRIDE" <<'YAML'
services:
  api:
    environment:
      AUTH_ENABLED: "false"
  worker:
    environment:
      AUTH_ENABLED: "false"
  beat:
    environment:
      AUTH_ENABLED: "false"
  migrate:
    environment:
      AUTH_ENABLED: "false"
YAML
COMPOSE=(docker compose -f "$ROOT/backend/docker-compose.yml" -f "$CI_OVERRIDE")
case "${1:-}" in
  start) "${COMPOSE[@]}" up -d --build --wait --wait-timeout 120 ;;
  logs) "${COMPOSE[@]}" logs --no-color --tail 150 ;;
  stop) "${COMPOSE[@]}" down --volumes --remove-orphans ;;
  *) echo 'Usage: bash scripts/ci-smoke.sh start|logs|stop' >&2; exit 2 ;;
esac
