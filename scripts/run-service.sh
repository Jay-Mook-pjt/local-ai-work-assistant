#!/usr/bin/env bash
# SI-L: runs ONE service in the foreground, in production mode (no --reload, `next start`).
# launchd calls this (scripts/launchd/install.sh); it can also be run by hand for a check.
#   scripts/run-service.sh backend|worker|frontend|backup
source "$(dirname "$0")/_common.sh"
case "${1:-}" in
  backend)
    cd "$ROOT/backend"
    exec .venv/bin/uvicorn app.main:app --host "$BACKEND_HOST" --port "$BACKEND_PORT" --no-access-log ;;
  worker)
    cd "$ROOT/backend"
    exec .venv/bin/python -m worker.main ;;
  frontend)
    cd "$ROOT/frontend"
    [[ -f .next/BUILD_ID ]] || { echo "프런트엔드 빌드가 없습니다. scripts/launchd/install.sh가 빌드합니다 (또는 npm run build)." >&2; exit 1; }
    exec npx next start -H "$FRONTEND_HOST" -p "$FRONTEND_PORT" ;;
  backup)
    cd "$ROOT/backend"
    exec .venv/bin/python -m app.ops.backup --label daily --keep "${BACKUP_KEEP:-30}" ;;
  *)
    echo "사용법: $0 backend|worker|frontend|backup" >&2; exit 2 ;;
esac
