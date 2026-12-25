#!/usr/bin/env bash
# Ops/dev separation PHASE 2/3: helpers shared by rc-test.sh and rehearse.sh (development Mac only, never packaged).
# Expects HERE (this folder) to be set by the caller.
set -euo pipefail
ROOT="$(cd "$HERE/../.." && pwd)"
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:$PATH"
SB="$ROOT/scripts/offline/no-network.sb"
PY="$ROOT/backend/.venv/bin/python"
PGBIN=/opt/homebrew/opt/postgresql@17/bin
TEST_ROOT="$HOME/Desktop/lawa-releases/rc-test"
TS="$(date +%Y%m%d-%H%M%S)"
die() { echo "❌ $*" >&2; exit 1; }
step() { echo "[$(date +%H:%M:%S)] $*"; }

ops_busy() {  # production meeting analysis or chat answer pending/running? (read-only)
  local n; n="$("$ROOT/scripts/release/ops-snapshot.sh" --busy 2>/dev/null || echo "?")"
  [[ "$n" != "0" ]] && { echo "운영 진행 중 작업: $n"; return 0; }
  return 1
}

make_db() {  # <name> → prints the DATABASE_URL (password only in the env file)
  local name="$1"
  [[ "$name" =~ ^lawa_r[ch]_[a-z0-9_]+$ ]] || die "DB 이름 규칙 위반: $name"
  PGPASSWORD="$(cat "$ROOT/database/secrets/pg-admin.pw")" "$PGBIN/psql" -w -X -q -h 127.0.0.1 -p 5433 -U lawa_dev_admin -d postgres \
    -c "CREATE DATABASE $name OWNER lawa_dev" >/dev/null
  "$PY" - "$ROOT/.env.dev" "$name" <<'PY'
import sys
from sqlalchemy.engine import make_url
line = next(l for l in open(sys.argv[1]) if l.startswith("DATABASE_URL="))
u = make_url(line.split("=", 1)[1].strip()).set(database=sys.argv[2])
assert u.port == 5433 and u.host == "127.0.0.1"
print(u.render_as_string(hide_password=False))
PY
}

write_env() {  # <file> <db url> <backend port> <frontend port> [cookie]
  umask 077
  {
    echo "APP_ENV=production"
    echo "BACKEND_HOST=127.0.0.1"; echo "BACKEND_PORT=$3"
    echo "FRONTEND_HOST=127.0.0.1"; echo "FRONTEND_PORT=$4"
    echo "CORS_ORIGINS=http://127.0.0.1:$4"
    echo "DATABASE_URL=$2"
    echo "STORAGE_DIR=storage"; echo "LOG_DIR=logs"
    echo "OLLAMA_BASE_URL=http://127.0.0.1:11434"
    echo "DIARIZATION_ENABLED=true"; echo "DIARIZATION_DEVICE=auto"; echo "LLM_ALLOW_CLOUD=false"   # same as production
    echo "LLM_UNLOAD_AFTER_JOB=false"   # never unload the shared Ollama's models (production may use them)
    [[ -n "${5:-}" ]] && echo "SESSION_COOKIE_NAME=$5"
  } >"$1"
  umask 022
}

PIDS=(); CUR_ROOT=""; CUR_PORTS=""
cleanup() { if [[ -n "$CUR_ROOT" ]]; then stop_app "$CUR_ROOT" $CUR_PORTS; fi; return 0; }
trap cleanup EXIT
start_app() {  # <root> <backend port> <frontend port>
  local r="$1" s
  CUR_ROOT="$r"; CUR_PORTS="$2 $3"
  for p in "$2" "$3"; do lsof -nP -iTCP:"$p" -sTCP:LISTEN >/dev/null 2>&1 && die "포트 $p 사용 중"; done
  for s in backend worker frontend; do
    # BACKEND_URL explicitly: v1.0.0's scripts do not export it and its upload route would fall back to :8000 (production)
    (cd "$r" && APP_ENV_FILE=.env BACKEND_URL="http://127.0.0.1:$2" nohup sandbox-exec -f "$SB" /bin/bash "$r/scripts/run-service.sh" "$s" >>"$r/logs/$s.out.log" 2>&1 &
     echo $! >"$r/logs/rc-$s.pid")
    PIDS+=("$(cat "$r/logs/rc-$s.pid")")
  done
  for _ in $(seq 1 90); do
    curl -fsS -m 2 "http://127.0.0.1:$2/api/health" >/dev/null 2>&1 && curl -fsS -m 5 -o /dev/null "http://127.0.0.1:$3/login" 2>/dev/null && break
    sleep 2
  done
  curl -fsS -m 5 "http://127.0.0.1:$2/api/health" || die "백엔드가 뜨지 않았습니다 ($r/logs)"
  echo
}

app_pids() {  # <root> → pids of app processes whose working directory is inside <root>
  local p cwd
  for p in $(pgrep -f "worker.main|uvicorn|next-server|next start|next dev|resource_tracker" || true); do
    cwd="$(lsof -a -p "$p" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
    [[ "$cwd" == "$1" || "$cwd" == "$1/"* ]] && echo "$p"
  done
}

stop_app() {  # <root> <backend port> <frontend port>
  local pid i
  for pid in ${PIDS[@]+"${PIDS[@]}"} $(app_pids "$1"); do kill "$pid" 2>/dev/null || true; done
  for i in $(seq 1 15); do [[ -z "$(app_pids "$1")" ]] && break; sleep 1; done
  for pid in $(app_pids "$1"); do kill -9 "$pid" 2>/dev/null || true; done
  PIDS=(); CUR_ROOT=""
  sleep 1
  [[ -z "$(app_pids "$1")" ]] && ! lsof -nP -iTCP:"$2" -iTCP:"$3" -sTCP:LISTEN >/dev/null 2>&1 && echo "  시험 앱 중지 확인 (프로세스 0개)" || echo "  ⚠️ 시험 앱 프로세스가 남아 있습니다"
}

health_line() { curl -fsS -m 5 "http://127.0.0.1:$1/api/health" | "$PY" "$HERE/rc_drive.py" health || true; }

check_no_ops_change() { "$ROOT/scripts/release/ops-snapshot.sh" >"$1"; }
