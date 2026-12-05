#!/usr/bin/env bash
# Ops/dev separation PHASE 1: prepares this development copy once (each step is skipped when already done).
# Run inside the development worktree, e.g.  git -C <production folder> worktree add -b develop ~/Desktop/lawa-dev main
#   PROD_ROOT=<production folder> scripts/dev/setup.sh
# The production folder is only READ (wheelhouse, node_modules and models are reused); its data is never copied.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PROD_ROOT="${PROD_ROOT:?PROD_ROOT=<운영 폴더> 를 지정하세요}"
PGBIN="${PGBIN:-/opt/homebrew/opt/postgresql@17/bin}"
[[ "$ROOT" != "$(cd "$PROD_ROOT" && pwd)" ]] || { echo "❌ 운영 폴더에서는 실행하지 않습니다" >&2; exit 1; }
umask 077

echo "1) Python 가상환경 (운영 wheelhouse로 오프라인 설치)"
if [[ ! -x "$ROOT/backend/.venv/bin/python" ]]; then
  (cd "$ROOT/backend" && UV_OFFLINE=1 uv venv -q -p 3.12 .venv \
    && uv pip install -q -p .venv/bin/python --offline --no-index --find-links "$PROD_ROOT/wheelhouse" -r requirements.lock.txt)
fi

echo "2) 프런트엔드 의존성 (운영 node_modules를 APFS 복제)"
[[ -d "$ROOT/frontend/node_modules" ]] || cp -Rc "$PROD_ROOT/frontend/node_modules" "$ROOT/frontend/node_modules"

echo "3) 개발 PostgreSQL 인스턴스 (127.0.0.1:5433, database/pg17)"
mkdir -p "$ROOT/database/secrets" "$ROOT/logs"
chmod 700 "$ROOT/database/secrets"
pw() { [[ -s "$1" ]] || python3 -I -c "import secrets;print(secrets.token_urlsafe(24))" >"$1"; }
pw "$ROOT/database/secrets/pg-admin.pw"; pw "$ROOT/database/secrets/pg-app.pw"
if [[ ! -f "$ROOT/database/pg17/PG_VERSION" ]]; then
  "$PGBIN/initdb" -D "$ROOT/database/pg17" -U lawa_dev_admin --pwfile="$ROOT/database/secrets/pg-admin.pw" \
    --auth-local=scram-sha-256 --auth-host=scram-sha-256 -E UTF8 --locale=C >/dev/null
  cat >>"$ROOT/database/pg17/postgresql.conf" <<CONF

# lawa-dev: development instance, never the production one (5432)
port = 5433
listen_addresses = '127.0.0.1'
unix_socket_directories = '$ROOT/database/pg17'
shared_buffers = 64MB
max_connections = 50
CONF
fi
if ! LC_ALL=C "$PGBIN/pg_ctl" -D "$ROOT/database/pg17" status >/dev/null 2>&1; then
  LC_ALL=C "$PGBIN/pg_ctl" -D "$ROOT/database/pg17" -l "$ROOT/logs/postgresql-dev.log" -w -t 30 start >/dev/null
fi
admin_psql() { PGPASSWORD="$(cat "$ROOT/database/secrets/pg-admin.pw")" "$PGBIN/psql" -w -X -q -h 127.0.0.1 -p 5433 -U lawa_dev_admin -d postgres "$@"; }
if [[ -z "$(admin_psql -A -t -c "select 1 from pg_roles where rolname='lawa_dev'")" ]]; then
  admin_psql -v pw="$(cat "$ROOT/database/secrets/pg-app.pw")" <<'SQL'
CREATE ROLE lawa_dev LOGIN PASSWORD :'pw' NOSUPERUSER CREATEDB NOCREATEROLE;  -- CREATEDB like production `lawa`: restore preview and PostgreSQL tests make throw-away DBs (this instance only)
CREATE DATABASE lawa_dev OWNER lawa_dev;
CREATE DATABASE lawa_dev_test OWNER lawa_dev;
REVOKE CONNECT ON DATABASE lawa_dev, lawa_dev_test FROM PUBLIC;
GRANT CONNECT ON DATABASE lawa_dev, lawa_dev_test TO lawa_dev;
SQL
fi

echo "4) .env.dev (.env.dev.example + 개발 DB 접속 정보)"
if [[ ! -f "$ROOT/.env.dev" ]]; then
  PW="$(python3 -I -c "import sys,urllib.parse;print(urllib.parse.quote(open(sys.argv[1]).read().strip(), safe=''))" "$ROOT/database/secrets/pg-app.pw")"
  sed -e "s#__PROD_ROOT__#$PROD_ROOT#g" -e "s#__DB_PASSWORD__#$PW#" "$ROOT/.env.dev.example" >"$ROOT/.env.dev"
fi

echo "5) 설정 확인"
"$ROOT/scripts/dev/guard.sh"
echo "완료. 시작: scripts/dev/start-dev.sh · 중지: scripts/dev/stop-dev.sh [--with-db]"
