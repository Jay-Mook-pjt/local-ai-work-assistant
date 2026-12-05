#!/usr/bin/env bash
# Ops/dev separation PHASE 1: refuses to start the development copy when its settings reach production.
# Checks the shell side (ports, frontend → backend URL) here and the backend side with app.ops.env_guard
# (database, folders, cookie, mail) — the same check the backend and worker run on start.
source "$(dirname "$0")/_dev.sh"
fail=0
bad() { echo "  - $1" >&2; fail=1; }
[[ "$(envval APP_ENV)" == "dev" ]] || bad "APP_ENV=dev 가 아닙니다"
[[ "$ROOT" != "$(envval PROD_ROOT)" ]] || bad "운영 폴더에서 개발 스크립트를 실행했습니다"
[[ "$BACKEND_PORT" != "8000" ]] || bad "백엔드 포트가 운영(8000)입니다"
[[ "$FRONTEND_PORT" != "3000" ]] || bad "프런트엔드 포트가 운영(3000)입니다"
[[ "$BACKEND_URL" != *":8000"* ]] || bad "프런트엔드가 운영 백엔드(:8000)로 연결됩니다"
[[ -n "$SESSION_COOKIE_NAME" && "$SESSION_COOKIE_NAME" != "lawa_session" ]] || bad "SESSION_COOKIE_NAME이 비었거나 운영 이름입니다"
if [[ -n "${DATABASE_URL:-}" ]]; then bad "셸에 DATABASE_URL이 설정되어 있습니다 (.env.dev보다 우선함). unset DATABASE_URL 후 다시 실행하세요"; fi
if [[ $fail == 1 ]]; then echo "❌ 개발 환경 설정 오류 — 시작하지 않습니다" >&2; exit 1; fi
cd "$ROOT/backend" && .venv/bin/python -m app.ops.env_guard
