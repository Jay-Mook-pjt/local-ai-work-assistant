#!/usr/bin/env bash
# Closed-network integration test.
# Runs Ollama, Backend, Worker, Frontend and a localhost SMTP relay inside a macOS
# sandbox that blocks every outbound connection and DNS (loopback only), with an
# isolated database/storage, then drives the app end to end.
#
# Usage: scripts/offline/run-offline-test.sh [check]      check = offline_check (default) | project_memory_e2e | project_intel_e2e
#                                                                 | si_e2e (SI-M: SI lifecycle across roles) | load_test (SI-M: 10 users)
#        SANDBOX=0 scripts/offline/run-offline-test.sh ...  same isolated stack, network not blocked
#        DB=sqlite|postgres                                 isolated database kind (default: what .env uses). PostgreSQL: a
#                                                           throw-away database lawa_e2e_<time> on the local server, dumped to
#                                                           the test data folder and dropped afterwards (KEEP_DB=1 keeps it)
#
# The regular services are stopped during the test and started again afterwards.
# The regular Homebrew Ollama service keeps running; the sandboxed copy listens on
# :11435 and reads the same model store (OLLAMA_NOPRUNE so nothing is deleted).
set -euo pipefail
source "$(dirname "$0")/../_common.sh"
SB="$ROOT/scripts/offline/no-network.sb"
CHECK="${1:-offline_check}"
[[ "$CHECK" =~ ^(offline_check|project_memory_e2e|project_intel_e2e|si_e2e|load_test)$ ]] || { echo "unknown check: $CHECK" >&2; exit 2; }
SANDBOX="${SANDBOX:-1}"
DATA="$(mktemp -d -t lawa-offline-data)"
OLLAMA_PORT=11435
PIDS=()
# Variables this test overrides. They are exported only for the sandboxed stack and
# must be removed before the regular services are started again (otherwise those
# would keep using the test database/storage/Ollama port).
TEST_VARS=(DATABASE_URL STORAGE_DIR LOG_DIR BACKUP_DIR OLLAMA_BASE_URL DIARIZATION_ENABLED LLM_ALLOW_CLOUD
  SMTP_HOST SMTP_PORT SMTP_USE_TLS SMTP_USERNAME SMTP_PASSWORD SMTP_KEYCHAIN_SERVICE SMTP_FROM HF_HOME E2E_USER E2E_PASSWORD)

cleanup() {
  for p in "${PIDS[@]:-}"; do [[ -n "$p" ]] && { pkill -TERM -P "$p" 2>/dev/null || true; kill -TERM "$p" 2>/dev/null || true; }; done
  sleep 2
  if [[ -n "${E2E_PG_DB:-}" ]]; then  # SI-M: the throw-away PostgreSQL database of this run (never the app's own)
    "$PGBIN/pg_dump" -Fc -d "$E2E_PG_DB" -f "$DATA/$E2E_PG_DB.dump" 2>/dev/null && echo "[offline] 테스트 DB 덤프: $DATA/$E2E_PG_DB.dump"
    if [[ "${KEEP_DB:-0}" != "1" ]]; then
      "$PGBIN/psql" -q -d postgres -c "DROP DATABASE IF EXISTS \"$E2E_PG_DB\" WITH (FORCE)" && echo "[offline] 테스트 DB $E2E_PG_DB 삭제"
    fi
  fi
  unset "${TEST_VARS[@]}"
  "$ROOT/scripts/start.sh" >/dev/null
  echo "[offline] 정상 서비스 재시작 완료. 테스트 데이터: $DATA (확인 후 삭제 가능)"
}
trap cleanup EXIT

mkdir -p "$DATA"/{storage,logs,mailbox/cur,mailbox/new,mailbox/tmp}
# SI-M: SQLite file or a throw-away PostgreSQL database (the same server and role as the app, a new database)
PGBIN="${PG_BIN_DIR:-/opt/homebrew/opt/postgresql@17/bin}"
APP_DB_URL="$(grep -E '^DATABASE_URL=' "$ENV_PATH" 2>/dev/null | tail -1 | cut -d= -f2- | awk '{print $1}' || true)"
DB="${DB:-$([[ "$APP_DB_URL" == postgresql* ]] && echo postgres || echo sqlite)}"
[[ "$DB" =~ ^(sqlite|postgres)$ ]] || { echo "DB=sqlite|postgres" >&2; exit 2; }
if [[ "$DB" == postgres ]]; then
  [[ "$APP_DB_URL" == postgresql* ]] || { echo "DB=postgres: .env의 DATABASE_URL이 PostgreSQL이 아닙니다 (역할·비밀번호를 거기서 씀)." >&2; exit 2; }
  "$PGBIN/pg_isready" -q -h 127.0.0.1 -p 5432 || { echo "PostgreSQL이 응답하지 않습니다." >&2; exit 1; }
  E2E_PG_DB="lawa_e2e_$(date +%Y%m%d_%H%M%S)"
  PG_ROLE="$(APP_DB_URL="$APP_DB_URL" "$ROOT/backend/.venv/bin/python" -c 'import os; from sqlalchemy.engine import make_url; print(make_url(os.environ["APP_DB_URL"]).username)')"
  "$PGBIN/psql" -q -v ON_ERROR_STOP=1 -d postgres -c "CREATE DATABASE \"$E2E_PG_DB\" OWNER \"$PG_ROLE\" ENCODING 'UTF8' TEMPLATE template0"
  export DATABASE_URL="${APP_DB_URL%/*}/$E2E_PG_DB"
else
  export DATABASE_URL="sqlite:///$DATA/meeting.db"
fi
export STORAGE_DIR="$DATA/storage" LOG_DIR="$DATA/logs" BACKUP_DIR="$DATA/backups"
export OLLAMA_BASE_URL="http://127.0.0.1:$OLLAMA_PORT" DIARIZATION_ENABLED=true LLM_ALLOW_CLOUD=false
export SMTP_HOST=127.0.0.1 SMTP_PORT=2525 SMTP_USE_TLS=false SMTP_USERNAME= SMTP_PASSWORD= SMTP_KEYCHAIN_SERVICE= SMTP_FROM=minutes@internal.test
export HF_HOME="$DATA/empty-hf-home"   # no Hugging Face cache: models must come from models/

"$ROOT/scripts/stop.sh" >/dev/null  # the regular services stop only now (after the database is ready)
run_sb() { if [[ "$SANDBOX" == "1" ]]; then sandbox-exec -f "$SB" "$@"; else "$@"; fi; }
echo "[offline] check=$CHECK sandbox=$SANDBOX db=$DB${E2E_PG_DB:+ ($E2E_PG_DB)} data=$DATA"

echo "[offline] sandboxed Ollama :$OLLAMA_PORT"
OLLAMA_HOST="127.0.0.1:$OLLAMA_PORT" OLLAMA_NO_CLOUD=1 OLLAMA_NOPRUNE=1 \
  run_sb /opt/homebrew/opt/ollama/bin/ollama serve >"$DATA/logs/ollama.log" 2>&1 & PIDS+=($!)
echo "[offline] sandboxed SMTP relay :2525 (stands in for an internal mail server)"
(cd "$ROOT/backend" && run_sb .venv/bin/python -m aiosmtpd -n -l 127.0.0.1:2525 -c aiosmtpd.handlers.Mailbox "$DATA/mailbox" >"$DATA/logs/smtp.log" 2>&1) & PIDS+=($!)
echo "[offline] sandboxed Backend / Worker / Frontend"
(cd "$ROOT/backend" && run_sb .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$BACKEND_PORT" >"$DATA/logs/backend.out.log" 2>&1) & PIDS+=($!)
(cd "$ROOT/backend" && run_sb .venv/bin/python -m worker.main >"$DATA/logs/worker.out.log" 2>&1) & PIDS+=($!)
(cd "$ROOT/frontend" && npm run build >"$DATA/logs/frontend-build.log" 2>&1 && run_sb npx next start -H 127.0.0.1 -p "$FRONTEND_PORT" >"$DATA/logs/frontend.out.log" 2>&1) & PIDS+=($!)

for _ in {1..120}; do curl -fsS -m 2 "http://127.0.0.1:$FRONTEND_PORT/api/health" >/dev/null 2>&1 && break; sleep 1; done
# PHASE C: a throwaway login for this isolated database only (never the real one)
export E2E_USER=offline-test E2E_PASSWORD="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24)"
(cd "$ROOT/backend" && LAWA_PASSWORD="$E2E_PASSWORD" run_sb .venv/bin/python -m app.core.auth create-user "$E2E_USER" >/dev/null)
# collect the real process ids (sandbox-exec execs the target, wrappers are subshells)
ALL=$(for p in "${PIDS[@]}"; do echo "$p"; pgrep -P "$p" || true; for c in $(pgrep -P "$p" || true); do pgrep -P "$c" || true; done; done | sort -u | tr '\n' ' ')

cd "$ROOT/backend"
OFFLINE_DATA_DIR="$DATA" OFFLINE_PIDS="$ALL" E2E_OLLAMA="http://127.0.0.1:$OLLAMA_PORT" E2E_LOG_DIR="$DATA/logs" \
  SANDBOX="$SANDBOX" .venv/bin/python -u -m "tests.integration.$CHECK"
