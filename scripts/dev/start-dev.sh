#!/usr/bin/env bash
# Ops/dev separation PHASE 1: starts the development copy — its PostgreSQL (:5433), backend (127.0.0.1:8001, --reload),
# worker and frontend (127.0.0.1:3001, next dev) — after the guard. Production (:3000/:8000) is not touched.
source "$(dirname "$0")/_dev.sh"
"$ROOT/scripts/dev/guard.sh"
"$ROOT/scripts/dev/pg.sh" start
exec "$ROOT/scripts/start.sh" dev   # same script as production, with .env.dev and the variables exported in _dev.sh
