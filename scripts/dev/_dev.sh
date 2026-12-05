#!/usr/bin/env bash
# Ops/dev separation PHASE 1: shared settings of the development copy (sourced by the other scripts/dev/*.sh).
# The development profile is .env.dev; nothing here reads or writes the production folder.
set -euo pipefail
export APP_ENV_FILE=".env.dev"
source "$(dirname "${BASH_SOURCE[0]}")/../_common.sh"
[[ -f "$ENV_PATH" ]] || { echo "❌ $ENV_PATH 이 없습니다. scripts/dev/setup.sh 를 먼저 실행하세요." >&2; exit 1; }
envval() { grep -E "^$1=" "$ENV_PATH" | tail -1 | cut -d= -f2- || true; }
PGBIN="${PGBIN:-/opt/homebrew/opt/postgresql@17/bin}"
DEV_PGDATA="$ROOT/database/pg17"
DEV_PGPORT=5433
export SESSION_COOKIE_NAME="$(envval SESSION_COOKIE_NAME)"
export BACKEND_URL="http://$BACKEND_HOST:$BACKEND_PORT"
export NEXT_PUBLIC_APP_ENV="dev"
