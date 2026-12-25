#!/usr/bin/env bash
# Ops/dev separation PHASE 1: the development PostgreSQL instance (127.0.0.1:5433, data in database/pg17).
# It is NOT the production instance (Homebrew service postgresql@17 on 5432), which this script never touches.
#   scripts/dev/pg.sh start|stop|status
source "$(dirname "$0")/_dev.sh"
[[ -d "$DEV_PGDATA" ]] || { echo "개발 DB 폴더가 없습니다 ($DEV_PGDATA). scripts/dev/setup.sh 를 실행하세요." >&2; exit 1; }
# LC_ALL: PostgreSQL refuses to start on macOS without a valid locale ("postmaster became multithreaded")
case "${1:-status}" in
  start)
    if LC_ALL=C "$PGBIN/pg_ctl" -D "$DEV_PGDATA" status >/dev/null 2>&1; then echo "개발 DB 이미 실행 중 (:$DEV_PGPORT)"; exit 0; fi
    LC_ALL=C "$PGBIN/pg_ctl" -D "$DEV_PGDATA" -l "$LOG_DIR/postgresql-dev.log" -w -t 30 start >/dev/null
    echo "개발 DB 시작 (127.0.0.1:$DEV_PGPORT)" ;;
  stop)
    LC_ALL=C "$PGBIN/pg_ctl" -D "$DEV_PGDATA" -m fast -w stop >/dev/null 2>&1 && echo "개발 DB 중지" || echo "개발 DB 실행 중 아님" ;;
  status)
    LC_ALL=C "$PGBIN/pg_ctl" -D "$DEV_PGDATA" status >/dev/null 2>&1 && echo "개발 DB 실행 중 (:$DEV_PGPORT)" || echo "개발 DB 중지됨" ;;
  *) echo "사용법: $0 start|stop|status" >&2; exit 2 ;;
esac
