#!/usr/bin/env bash
# Ops/dev separation PHASE 2/3: puts back the code (and, if needed, the database and storage) of the installation
# as it was before the last ./upgrade.sh. Uses .previous/LAST_UPGRADE and its UPGRADE.json; deletes nothing.
#
#   ./rollback.sh --target <installation folder> [--with-db] [--yes]
#
#   app only (default when the release's rollback class is app_only): the previous code comes back, the database
#                and storage stay as they are now (records made after the upgrade are kept).
#   --with-db  (forced when the class is db_restore): ALSO restores the database and storage from the backups taken
#                by upgrade.sh. Records made after the upgrade are LOST; the current database is backed up first
#                (label `rollback`) and the current storage folder is kept as storage.rolledback-<time>.
# The app must be stopped.
source "$(dirname "$0")/_release.sh"
TARGET=""; WITH_DB=0; YES=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --with-db) WITH_DB=1; shift ;;
    --yes) YES=1; shift ;;
    *) die "알 수 없는 옵션: $1" ;;
  esac
done
[[ -n "$TARGET" && -d "$TARGET" ]] || die "사용법: ./rollback.sh --target <설치 폴더> [--with-db]"
TARGET="$(cd "$TARGET" && pwd)"
LAST="$(cat "$TARGET/.previous/LAST_UPGRADE" 2>/dev/null)" || die "되돌릴 업그레이드 기록이 없습니다 (.previous/LAST_UPGRADE)"
PREV="$TARGET/.previous/$LAST"; REC="$PREV/UPGRADE.json"
[[ -f "$REC" && -d "$PREV/code" ]] || die "업그레이드 기록이 불완전합니다: $PREV"
r() { plutil -extract "$1" raw -o - "$REC"; }
CLASS="$(r rollback)"; [[ "$CLASS" == db_restore ]] && WITH_DB=1
ENV="$TARGET/.env"
BPORT="$(envfile_val "$ENV" BACKEND_PORT 8000)"; FPORT="$(envfile_val "$ENV" FRONTEND_PORT 3000)"
if running_on "$BPORT" || running_on "$FPORT" || pgrep -f "$TARGET/backend/.venv/bin/python -m worker.main" >/dev/null; then
  die "앱이 실행 중입니다 — 먼저 멈추세요"
fi
TS="$(date +%Y%m%d-%H%M%S)"
echo "되돌리기: v$(r to_version) ($(r to_commit)) → v$(r from_version) ($(r from_commit)) · 분류 $CLASS · DB·storage 복원: $([[ $WITH_DB == 1 ]] && echo 예 || echo 아니오)"
if [[ $YES != 1 ]]; then
  read -r -p "진행할까요? [y/N] " a; [[ "$a" == y || "$a" == Y ]] || die "취소했습니다"
fi

if [[ $WITH_DB == 1 ]]; then
  step "1) 지금 DB 백업(label rollback) 후 업그레이드 직전 DB·storage 복원"
  (cd "$TARGET/backend" && APP_ENV_FILE=.env .venv/bin/python -m app.ops.backup --label rollback --keep 0) || die "지금 DB 백업 실패 — 아무것도 바꾸지 않았습니다"
  DB_BACKUP="$(r db_backup)"; [[ -f "$DB_BACKUP" ]] || die "DB 백업 파일이 없습니다: $DB_BACKUP"
  (cd "$TARGET/backend" && APP_ENV_FILE=.env .venv/bin/python - "$DB_BACKUP" <<'PY'
import os, shutil, subprocess, sys
from sqlalchemy.engine import make_url
from app.config import get_settings
src = sys.argv[1]
url = make_url(get_settings().resolved_database_url)
if url.get_backend_name() == "sqlite":
    dst = url.database
    for suffix in ("-wal", "-shm"):
        if os.path.exists(dst + suffix):
            os.replace(dst + suffix, dst + suffix + ".rolledback")
    shutil.copy2(src, dst)
    print(f"  SQLite 복원: {os.path.basename(src)}")
else:
    pg_bin = os.environ.get("PG_BIN_DIR", "/opt/homebrew/opt/postgresql@17/bin")
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    subprocess.run([f"{pg_bin}/pg_restore", "-h", url.host or "127.0.0.1", "-p", str(url.port or 5432), "-U", url.username or "",
                    "-d", url.database, "--clean", "--if-exists", "--no-owner", "--single-transaction", src], env=env, check=True)
    print(f"  PostgreSQL 복원: {os.path.basename(src)} → {url.database}")
PY
  ) || die "DB 복원 실패 — 코드는 아직 바꾸지 않았습니다. 'rollback' 백업으로 지금 상태를 되살릴 수 있습니다"
  SB="$(r storage_backup)"; SD="$(r storage_dir)"
  if [[ -n "$SB" && -d "$SB" ]]; then
    [[ -d "$SD" ]] && mv "$SD" "$SD.rolledback-$TS"
    cp -Rc "$SB" "$SD" 2>/dev/null || cp -R "$SB" "$SD"
    echo "  storage 복원: $(find "$SD" -type f | wc -l | tr -d ' ')개 파일 (지금 것은 $SD.rolledback-$TS)"
  fi
fi

step "2) 코드 되돌리기"
OUT="$TARGET/.previous/rolledback-$(r to_version)-$TS"
mkdir -p "$OUT"
shopt -s dotglob nullglob
for e in "$TARGET"/*; do n="$(basename "$e")"; is_data_entry "$n" || mv "$e" "$OUT/$n"; done
for e in "$PREV/code"/*; do mv "$e" "$TARGET/$(basename "$e")"; done
shopt -u dotglob nullglob
[[ -f "$TARGET/INSTALLED.json" ]] && mv "$TARGET/INSTALLED.json" "$OUT/INSTALLED.json"
[[ -f "$PREV/INSTALLED.json" ]] && cp "$PREV/INSTALLED.json" "$TARGET/INSTALLED.json"
rm "$TARGET/.previous/LAST_UPGRADE"   # a marker file only; the folders stay
step "✅ 되돌리기 완료: v$(r from_version) ($(r from_commit)). 되돌린 새 코드: $OUT"
echo "시작 후 확인: curl -s http://127.0.0.1:$BPORT/api/health"
