#!/usr/bin/env bash
# SI-L: moves the running app from SQLite to PostgreSQL (docs/DEPLOY.md ‘PostgreSQL 전환’).
#
#   scripts/switch-to-postgres.sh [--yes] [--no-restart] [--db lawa] [--role lawa]
#
# 1. checks PostgreSQL answers on 127.0.0.1 and .env still uses SQLite
# 2. stops the app (scripts/stop.sh) so nothing is written while copying
# 3. backs up the SQLite file to database/backups/<name>-before-postgres-<time>.db  (the SQLite file itself is never changed)
# 4. creates the database role/database if missing and gives the role a NEW random password (stored only in .env)
# 5. copies everything with `python -m app.db.transfer --execute` (refuses a target that already has data) and verifies
#    every table (row counts and every value). On any failure .env is NOT changed and the app is started again on SQLite.
# 6. keeps a copy of .env as .env.before-postgres-<time>, then points DATABASE_URL at PostgreSQL
# 7. starts the app again (dev mode, as start.sh) unless --no-restart
# Back to SQLite: copy .env.before-postgres-<time> back to .env and restart — records made on PostgreSQL after the switch
# are then NOT in SQLite (docs/DEPLOY.md ‘되돌리기’).
set -euo pipefail
source "$(dirname "$0")/_common.sh"
YES=0; RESTART=1; DBNAME=lawa; ROLE=lawa
while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes) YES=1 ;; --no-restart) RESTART=0 ;;
    --db) DBNAME="$2"; shift ;; --role) ROLE="$2"; shift ;;
    *) echo "알 수 없는 옵션: $1" >&2; exit 2 ;;
  esac; shift
done
[[ "$DBNAME" =~ ^[a-z_][a-z0-9_]{0,40}$ && "$ROLE" =~ ^[a-z_][a-z0-9_]{0,40}$ ]] || { echo "DB·역할 이름은 영문 소문자·숫자·_ 만" >&2; exit 2; }
PGBIN="${PG_BIN_DIR:-/opt/homebrew/opt/postgresql@17/bin}"
PY="$ROOT/backend/.venv/bin/python"

[[ -f "$ENV_PATH" ]] || { echo "$ENV_PATH 이 없습니다." >&2; exit 1; }
CUR="$(grep -E '^DATABASE_URL=' "$ENV_PATH" | tail -1 | cut -d= -f2- || true)"; CUR="${CUR:-sqlite:///database/meeting.db}"
[[ "$CUR" == sqlite:///* ]] || { echo "이미 SQLite가 아닙니다: DATABASE_URL=${CUR%%:*}…" >&2; exit 1; }
SQLITE_PATH="${CUR#sqlite:///}"; [[ "$SQLITE_PATH" == /* ]] || SQLITE_PATH="$ROOT/$SQLITE_PATH"
[[ -f "$SQLITE_PATH" ]] || { echo "SQLite 파일이 없습니다: $SQLITE_PATH" >&2; exit 1; }
"$PGBIN/pg_isready" -q -h 127.0.0.1 -p 5432 || { echo "PostgreSQL이 응답하지 않습니다. 먼저: brew services start postgresql@17" >&2; exit 1; }

echo "SQLite: $SQLITE_PATH → PostgreSQL: $ROLE@127.0.0.1:5432/$DBNAME"
if [[ $YES != 1 ]]; then
  read -r -p "앱을 잠시 멈추고 전환합니다. 계속할까요? (yes 입력) " ans; [[ "$ans" == "yes" ]] || { echo "취소했습니다."; exit 1; }
fi

echo "1) 앱 중지"; "$ROOT/scripts/stop.sh"
STAMP="$(date +%Y%m%d-%H%M%S)"
BK="$(dirname "$SQLITE_PATH")/backups/$(basename "$SQLITE_PATH" .db)-before-postgres-$STAMP.db"
echo "2) SQLite 백업: $BK"
"$PY" - "$SQLITE_PATH" "$BK" <<'PYEOF'
import sqlite3, sys, pathlib
pathlib.Path(sys.argv[2]).parent.mkdir(parents=True, exist_ok=True)
s = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True); d = sqlite3.connect(sys.argv[2]); s.backup(d)
assert d.execute("PRAGMA integrity_check").fetchone()[0] == "ok"; d.close(); s.close()
PYEOF

restart_sqlite() { [[ $RESTART == 1 ]] && "$ROOT/scripts/start.sh" >/dev/null && echo "앱을 SQLite로 다시 시작했습니다."; }

echo "3) PostgreSQL 역할·데이터베이스"
PW="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(24))')"
# The OS user's own local socket (trust, as Homebrew sets it up) is used only for this administration step.
"$PGBIN/psql" -q -v ON_ERROR_STOP=1 -d postgres -v role="$ROLE" -v pw="$PW" -v db="$DBNAME" <<'SQL' || { restart_sqlite; exit 1; }
SELECT format('CREATE ROLE %I LOGIN', :'role') WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec
SELECT format('ALTER ROLE %I PASSWORD %L', :'role', :'pw') \gexec
SELECT format('CREATE DATABASE %I OWNER %I ENCODING ''UTF8'' TEMPLATE template0', :'db', :'role') WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
SQL

echo "4) 데이터 이전·검증"
URL="postgresql+psycopg://$ROLE@127.0.0.1:5432/$DBNAME"
if ! (cd "$ROOT/backend" && PGPASSWORD="$PW" APP_ENV_FILE="$APP_ENV_FILE" "$PY" -m app.db.transfer --source "sqlite:///$SQLITE_PATH" --target "$URL" --execute); then
  echo "이전·검증에 실패했습니다. .env는 바꾸지 않았습니다." >&2; restart_sqlite; exit 1
fi

echo "5) .env 변경 (이전 파일: .env.before-postgres-$STAMP)"
cp "$ENV_PATH" "$ENV_PATH.before-postgres-$STAMP"
chmod 600 "$ENV_PATH.before-postgres-$STAMP"
"$PY" - "$ENV_PATH" "postgresql+psycopg://$ROLE:$PW@127.0.0.1:5432/$DBNAME" <<'PYEOF'
import sys, re
p, url = sys.argv[1], sys.argv[2]
s = open(p).read()
line = f"DATABASE_URL={url}  # SI-L: PostgreSQL (switch-to-postgres.sh)"
s = re.sub(r"(?m)^DATABASE_URL=.*$", lambda m: line, s) if re.search(r"(?m)^DATABASE_URL=", s) else s.rstrip("\n") + "\n" + line + "\n"
open(p, "w").write(s)
PYEOF
chmod 600 "$ENV_PATH"

if [[ $RESTART == 1 ]]; then
  echo "6) 앱 시작"; "$ROOT/scripts/start.sh"
  sleep 5; curl -fsS -m 5 "http://$BACKEND_HOST:$BACKEND_PORT/api/health" >/dev/null && echo "상태 확인: 정상" || echo "상태 확인 실패: logs/backend.out.log 를 확인하세요." >&2
fi
echo "전환 완료. 재부팅 후에도 PostgreSQL이 켜지도록: brew services start postgresql@17"
