#!/usr/bin/env bash
# Ops/dev separation PHASE 2: release-candidate tests on THIS Mac, fully apart from production.
#
#   scripts/release/rc-test.sh fresh   <package>                 new install → first account → meeting analysis → chat
#   scripts/release/rc-test.sh upgrade <old package> <package>   install old → make data → upgrade → nothing lost → works
#
# Isolation: installs under ~/Desktop/lawa-releases/rc-test/, databases lawa_rc_* on the DEVELOPMENT PostgreSQL
# (127.0.0.1:5433), ports 8102/3102 (fresh) and 8103/3103 (upgrade) on 127.0.0.1 only. install/upgrade and every
# app process run inside the no-network sandbox (scripts/offline/no-network.sb: only localhost). LLM calls go to the
# shared Ollama (127.0.0.1:11434) — refuses to start while production has a meeting analysis queued or running.
# Nothing in the production folder or the production database is written; databases and folders made here are kept.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:$PATH"
SB="$ROOT/scripts/offline/no-network.sb"
PY="$ROOT/backend/.venv/bin/python"
PGBIN=/opt/homebrew/opt/postgresql@17/bin
AUDIO="${RC_AUDIO:-$ROOT/scripts/release/testdata/synth-meeting.wav}"
TEST_ROOT="$HOME/Desktop/lawa-releases/rc-test"
TS="$(date +%Y%m%d-%H%M%S)"
die() { echo "❌ $*" >&2; exit 1; }
step() { echo "[$(date +%H:%M:%S)] $*"; }

MODE="${1:?사용법: rc-test.sh fresh <패키지> | upgrade <이전 패키지> <패키지>}"
[[ -f "$AUDIO" ]] || die "합성 회의 음성이 없습니다: $AUDIO"
[[ -f "$ROOT/.env.dev" ]] || die ".env.dev 없음"

ops_busy() {  # production meeting analysis or chat answer pending/running? (read-only)
  local n; n="$("$ROOT/scripts/release/ops-snapshot.sh" --busy 2>/dev/null || echo "?")"
  [[ "$n" != "0" ]] && { echo "운영 진행 중 작업: $n"; return 0; }
  return 1
}

make_db() {  # <name> → prints the DATABASE_URL (password only in the env file)
  local name="$1"
  [[ "$name" =~ ^lawa_rc_[a-z0-9_]+$ ]] || die "DB 이름 규칙 위반: $name"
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
  for p in $(pgrep -f "worker.main|uvicorn|next-server|next start|resource_tracker" || true); do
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

case "$MODE" in
  fresh)
    PKG="$(cd "${2:?패키지}" && pwd)"; T="$TEST_ROOT/fresh-$(basename "$PKG")-$TS"; BP=8102; FP=3102
    mkdir -p "$T"; exec > >(tee -a "$T/rc-test.log") 2>&1
    ops_busy && die "운영에서 회의 분석이 진행 중입니다. 끝난 뒤 다시 실행하세요."
    check_no_ops_change "$T/ops-before.txt"
    step "1) 시험 DB (개발 인스턴스 :5433)"; URL="$(make_db "lawa_rc_fresh_${TS//-/_}")"; write_env "$T/site.env" "$URL" $BP $FP lawa_rc_session
    step "2) 신규 설치 (네트워크 차단)"; sandbox-exec -f "$SB" "$PKG/install.sh" --target "$T/app" --env "$T/site.env"
    step "3) 시작 (네트워크 차단)"; start_app "$T/app" $BP $FP; health_line $BP
    step "4) 첫 계정 · 프로젝트 · 회의 분석 · 업무 · 문서 · 채팅 (프런트엔드 :$FP 경유)"
    rc=0; "$PY" "$HERE/rc_drive.py" e2e --base "http://127.0.0.1:$FP" --root "$T/app" --audio "$AUDIO" --secret "$T/secrets/admin.txt" --state "$T/state.json" --label fresh || rc=$?
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-after.json"
    stop_app "$T/app" $BP $FP
    check_no_ops_change "$T/ops-after.txt"; diff -q "$T/ops-before.txt" "$T/ops-after.txt" >/dev/null && echo "운영 DB 건수·파일 수: 변화 없음" || { echo "⚠️ 운영 쪽 수치가 달라졌습니다(운영 사용 중일 수 있음):"; diff "$T/ops-before.txt" "$T/ops-after.txt" || true; }
    step "결과: $([[ $rc == 0 ]] && echo 통과 || echo 실패) · 기록 $T"; exit $rc ;;
  upgrade)
    OLD="$(cd "${2:?이전 패키지}" && pwd)"; PKG="$(cd "${3:?패키지}" && pwd)"; T="$TEST_ROOT/upgrade-$(basename "$OLD")-to-$(basename "$PKG")-$TS"; BP=8103; FP=3103
    mkdir -p "$T"; exec > >(tee -a "$T/rc-test.log") 2>&1
    ops_busy && die "운영에서 회의 분석이 진행 중입니다. 끝난 뒤 다시 실행하세요."
    check_no_ops_change "$T/ops-before.txt"
    step "1) 시험 DB와 이전 버전 설치 ($(basename "$OLD"))"; URL="$(make_db "lawa_rc_upg_${TS//-/_}")"; write_env "$T/site.env" "$URL" $BP $FP
    sandbox-exec -f "$SB" "$OLD/install.sh" --target "$T/app" --env "$T/site.env"
    step "2) 이전 버전으로 데이터 만들기"; start_app "$T/app" $BP $FP; health_line $BP
    "$PY" "$HERE/rc_drive.py" e2e --base "http://127.0.0.1:$FP" --root "$T/app" --audio "$AUDIO" --secret "$T/secrets/admin.txt" --state "$T/state.json" --label "이전버전"
    stop_app "$T/app" $BP $FP
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-before.json"
    step "3) 업그레이드 (네트워크 차단)"; sandbox-exec -f "$SB" "$PKG/upgrade.sh" --target "$T/app" --yes
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-after-upgrade.json"
    rc=0; step "4) 업그레이드 직후 비교 (앱 시작 전)"; "$PY" "$HERE/rc_drive.py" compare "$T/db-before.json" "$T/db-after-upgrade.json" || rc=1
    step "5) 새 버전 시작 · 기존 세션 · 기록 · 파일 · 새 채팅"; start_app "$T/app" $BP $FP; health_line $BP
    "$PY" "$HERE/rc_drive.py" verify --base "http://127.0.0.1:$FP" --state "$T/state.json" --secret "$T/secrets/admin.txt" || rc=1
    stop_app "$T/app" $BP $FP
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-final.json"
    "$PY" "$HERE/rc_drive.py" compare "$T/db-before.json" "$T/db-final.json" || echo "(새 채팅 등 사용으로 늘어난 건수는 정상)"
    check_no_ops_change "$T/ops-after.txt"; diff -q "$T/ops-before.txt" "$T/ops-after.txt" >/dev/null && echo "운영 DB 건수·파일 수: 변화 없음" || { echo "⚠️ 운영 쪽 수치가 달라졌습니다(운영 사용 중일 수 있음):"; diff "$T/ops-before.txt" "$T/ops-after.txt" || true; }
    step "결과: $([[ $rc == 0 ]] && echo 통과 || echo 실패) · 기록 $T"; exit $rc ;;
  *) die "fresh 또는 upgrade" ;;
esac
