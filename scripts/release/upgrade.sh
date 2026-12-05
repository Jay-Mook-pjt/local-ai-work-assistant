#!/usr/bin/env bash
# Ops/dev separation PHASE 2: UPGRADE an existing installation to this release package (no internet needed).
#
#   ./upgrade.sh --target <installation folder> [--yes]
#
# The app must be stopped first (launchd: scripts/launchd/uninstall.sh, or scripts/stop.sh). Steps:
#   1. check the package (SHA256SUMS) and the installation (settings, current version, nothing running)
#   2. back up the database (the installation's own backup: pg_dump / SQLite copy, label `upgrade`) and storage/
#      at the same moment, into the backup folder
#   3. move the current code (everything except .env*, database/, storage/, logs/, models/, wheelhouse/, .git) to
#      .previous/<version>-<time>/  — kept for ./rollback.sh, nothing is deleted
#   4. unpack the new code, build its Python environment from the package's wheels, check the frontend build
#   5. apply the database migrations now (while the app is stopped), so a failure shows here and not at start-up
# Any failure in 3–5 puts the previous code back. Data folders and settings are never replaced.
source "$(dirname "$0")/_release.sh"
TARGET=""; YES=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --yes) YES=1; shift ;;
    *) die "알 수 없는 옵션: $1" ;;
  esac
done
[[ -n "$TARGET" && -d "$TARGET/backend" ]] || die "사용법: ./upgrade.sh --target <설치 폴더> (backend/가 있는 폴더)"
TARGET="$(cd "$TARGET" && pwd)"
[[ "$TARGET" != "$PKG" && "$TARGET/" != "$PKG/"* ]] || die "패키지 폴더 안에는 설치할 수 없습니다"
ENV="$TARGET/.env"; [[ -f "$ENV" ]] || die "설정 파일이 없습니다: $ENV"
TS="$(date +%Y%m%d-%H%M%S)"

step "1) 패키지와 설치 확인"
verify_package
check_prereqs
FROM_VER="$(mf version "$TARGET/INSTALLED.json" || cat "$TARGET/VERSION" 2>/dev/null || echo unknown)"
FROM_COMMIT="$(cat "$TARGET/RELEASE_COMMIT" 2>/dev/null || git -C "$TARGET" rev-parse --short=7 HEAD 2>/dev/null || echo unknown)"
TO_VER="$(mf version)"; TO_COMMIT="$(mf commit_short)"
echo "  현재: v$FROM_VER ($FROM_COMMIT) → 새 버전: v$TO_VER ($TO_COMMIT) · 되돌리기 분류: $(mf rollback)"
[[ "$FROM_COMMIT" != "$TO_COMMIT" ]] || die "이미 같은 릴리스입니다"
BPORT="$(envfile_val "$ENV" BACKEND_PORT 8000)"; FPORT="$(envfile_val "$ENV" FRONTEND_PORT 3000)"
RUNNING=()
running_on "$BPORT" && RUNNING+=("백엔드 :$BPORT")
running_on "$FPORT" && RUNNING+=("프런트엔드 :$FPORT")
pgrep -f "$TARGET/backend/.venv/bin/python -m worker.main" >/dev/null && RUNNING+=("worker")
for f in "$TARGET"/logs/run/*.pid; do [[ -f "$f" ]] && kill -0 "$(cat "$f")" 2>/dev/null && RUNNING+=("$(basename "$f" .pid)"); done
[[ ${#RUNNING[@]} -eq 0 ]] || die "앱이 실행 중입니다: ${RUNNING[*]} — 먼저 멈추세요 (scripts/launchd/uninstall.sh 또는 scripts/stop.sh)"
if [[ $YES != 1 ]]; then
  read -r -p "업그레이드를 진행할까요? (DB·storage 백업 후 코드를 교체합니다) [y/N] " a
  [[ "$a" == y || "$a" == Y ]] || die "취소했습니다"
fi

step "2) 백업 (DB + storage, 같은 시각 $TS)"
OLD_PY="$TARGET/backend/.venv/bin/python"
BACKUP_OUT="$(cd "$TARGET/backend" && APP_ENV_FILE=.env "$OLD_PY" -m app.ops.backup --label upgrade --keep 0)" || die "DB 백업 실패 — 아무것도 바꾸지 않았습니다"
echo "  $BACKUP_OUT"
DB_BACKUP_NAME="$(sed -nE 's/^백업: ([^ ]+) .*/\1/p' <<<"$BACKUP_OUT")"
read -r BACKUP_DIR STORAGE_DIR DB_KIND <<<"$(cd "$TARGET/backend" && APP_ENV_FILE=.env "$OLD_PY" -c '
from app.config import get_settings; from app.services import admin
s = get_settings(); print(admin.backup_dir(), s.storage_dir, s.resolved_database_url.split(":", 1)[0])')"
STORAGE_BACKUP="$BACKUP_DIR/storage-upgrade-$TS"
if [[ -d "$STORAGE_DIR" ]]; then
  cp -Rc "$STORAGE_DIR" "$STORAGE_BACKUP" 2>/dev/null || cp -R "$STORAGE_DIR" "$STORAGE_BACKUP"
  n1="$(find "$STORAGE_DIR" -type f | wc -l | tr -d ' ')"; n2="$(find "$STORAGE_BACKUP" -type f | wc -l | tr -d ' ')"
  [[ "$n1" == "$n2" ]] || die "storage 백업 파일 수가 다릅니다 ($n1 ≠ $n2) — 코드를 바꾸지 않았습니다"
  echo "  storage: 파일 $n1개 → $STORAGE_BACKUP"
else
  STORAGE_BACKUP=""; echo "  storage 폴더 없음"
fi

step "3) 현재 코드 보관 → .previous/$FROM_VER-$TS"
PREV="$TARGET/.previous/$FROM_VER-$TS"
mkdir -p "$PREV/code"
MOVED=()
shopt -s dotglob nullglob
for e in "$TARGET"/*; do
  n="$(basename "$e")"
  is_data_entry "$n" && continue
  mv "$e" "$PREV/code/$n"; MOVED+=("$n")
done
shopt -u dotglob nullglob
cp "$TARGET/INSTALLED.json" "$PREV/INSTALLED.json" 2>/dev/null || true
cat >"$PREV/UPGRADE.json" <<JSON
{"from_version": "$FROM_VER", "from_commit": "$FROM_COMMIT", "to_version": "$TO_VER", "to_commit": "$TO_COMMIT",
 "at": "$TS", "rollback": "$(mf rollback)", "db_kind": "$DB_KIND", "db_backup": "$BACKUP_DIR/$DB_BACKUP_NAME",
 "storage_dir": "$STORAGE_DIR", "storage_backup": "$STORAGE_BACKUP", "package": "$PKG"}
JSON
echo "$FROM_VER-$TS" >"$TARGET/.previous/LAST_UPGRADE"
echo "  옮긴 항목 ${#MOVED[@]}개 (데이터·설정은 그대로)"

restore_previous() {
  local code=$?
  [[ $code -eq 0 ]] && return
  echo "⚠️ 업그레이드 실패 — 이전 코드로 되돌립니다" >&2
  local failed="$TARGET/.previous/failed-$TO_VER-$TS"
  mkdir -p "$failed"
  shopt -s dotglob nullglob
  for e in "$TARGET"/*; do n="$(basename "$e")"; is_data_entry "$n" || mv "$e" "$failed/$n"; done
  for e in "$PREV/code"/*; do mv "$e" "$TARGET/$(basename "$e")"; done
  shopt -u dotglob nullglob
  echo "  이전 코드 복원 완료 (실패한 새 코드: $failed)" >&2
  echo "  DB 마이그레이션이 일부 적용됐을 수 있으면 DB를 백업에서 복원하세요: $BACKUP_DIR/$DB_BACKUP_NAME (./rollback.sh 참고)" >&2
}
trap restore_previous EXIT

step "4) 새 코드 풀기 · Python 환경 · 프런트엔드"
tar -xzf "$PKG/app.tar.gz" -C "$TARGET"
tar -xzf "$PKG/frontend-runtime.tar.gz" -C "$TARGET"
mkdir -p "$TARGET/logs"
make_venv "$TARGET" "$TARGET/backend/.venv"
ensure_frontend_build "$TARGET" "$ENV"
MISSING="$(comm -13 <(grep -oE '^[A-Z_]+=' "$ENV" | sort -u) <(grep -oE '^#? ?[A-Z_]+=' "$TARGET/.env.example" | sed 's/^# \{0,1\}//' | sort -u) | tr -d '=' | tr '\n' ' ')"
[[ -z "$MISSING" ]] || echo "  참고: 새 버전 .env.example에 있고 지금 .env에 없는 설정(기본값 사용): $MISSING"

step "5) DB 마이그레이션 (앱 중지 상태에서 미리 적용)"
(cd "$TARGET/backend" && APP_ENV_FILE=.env .venv/bin/python - <<'PY'
from sqlalchemy import text
from app.db.session import engine, init_db
init_db()
with engine.connect() as c:
    v = c.execute(text("SELECT max(version) FROM schema_version")).scalar()
print(f"  schema_version 최신: {v:04d}" if v is not None else "  schema_version: 없음")
PY
)
write_installed "$TARGET" upgrade "$PREV/INSTALLED.json"
trap - EXIT
step "✅ 업그레이드 완료: v$FROM_VER → v$TO_VER ($TO_COMMIT)"
cat <<MSG
다음 단계:
  - 시작: scripts/launchd/install.sh (상시 실행) 또는 scripts/run-service.sh backend|worker|frontend
  - 확인: curl -s http://127.0.0.1:$BPORT/api/health  → version $TO_VER, commit $TO_COMMIT
  - 되돌리기: ./rollback.sh --target $TARGET   (백업: $BACKUP_DIR/$DB_BACKUP_NAME, ${STORAGE_BACKUP:-storage 없음})
MSG
