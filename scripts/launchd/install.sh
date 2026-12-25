#!/usr/bin/env bash
# SI-L: registers the app as launchd services for THIS user (always on, restarted when it stops, started at login).
#
#   scripts/launchd/install.sh            # build the frontend, stop start.sh processes, register and start
#   scripts/launchd/install.sh --dry-run  # only write the plist files to logs/launchd-preview/ (nothing registered)
#
# Services (label prefix kr.lawa.):
#   backend   uvicorn on 127.0.0.1:BACKEND_PORT (no --reload)      worker   job queue
#   frontend  next start on 0.0.0.0:FRONTEND_PORT (production)     backup   daily at 03:00, keeps 30 daily backups
# Logs: logs/<service>.out.log (archived when > 50 MB by the backup job, never deleted).
# PostgreSQL (when DATABASE_URL is postgresql…) is a separate Homebrew service: brew services start postgresql@17
# Remove: scripts/launchd/uninstall.sh
set -euo pipefail
source "$(dirname "$0")/../_common.sh"
DRY=0; [[ "${1:-}" == "--dry-run" ]] && DRY=1
PREFIX="${LAWA_LABEL_PREFIX:-kr.lawa}"
AGENTS="$HOME/Library/LaunchAgents"
OUT="$AGENTS"; [[ $DRY == 1 ]] && OUT="$LOG_DIR/launchd-preview"
mkdir -p "$OUT"

plist() {  # name keepalive schedule
  local name="$1" keep="$2" sched="$3" file="$OUT/$PREFIX.$1.plist"
  {
    cat <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$PREFIX.$name</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$ROOT/scripts/run-service.sh</string><string>$name</string></array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key>
  <dict><key>APP_ENV_FILE</key><string>$APP_ENV_FILE</string></dict>
  <key>StandardOutPath</key><string>$LOG_DIR/$name.out.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/$name.out.log</string>
  <key>ProcessType</key><string>Standard</string>
P
    if [[ "$keep" == 1 ]]; then
      echo "  <key>RunAtLoad</key><true/>"
      echo "  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>"
      echo "  <key>ThrottleInterval</key><integer>10</integer>"
      echo "  <key>ExitTimeOut</key><integer>15</integer>"
    fi
    [[ -n "$sched" ]] && echo "  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>0</integer></dict>"
    echo "</dict>"
    echo "</plist>"
  } >"$file"
  plutil -lint "$file" >/dev/null
  echo "$file"
}

FILES=()
for s in backend worker frontend; do FILES+=("$(plist "$s" 1 "")"); done
FILES+=("$(plist backup 0 daily)")

# macOS privacy protection (TCC): services started by launchd may not read Desktop/Documents/Downloads (or iCloud
# Drive) folders. They would fail with exit code 78 (EX_CONFIG) and be restarted forever — refuse instead.
case "$ROOT/" in
  "$HOME/Desktop/"*|"$HOME/Documents/"*|"$HOME/Downloads/"*|"$HOME/Library/Mobile Documents/"*)
    [[ $DRY == 1 ]] && echo "⚠️  이 위치($ROOT)는 macOS 개인정보 보호 폴더라 실제 등록하면 서비스가 시작되지 않습니다." >&2
    [[ $DRY == 1 ]] || { echo "❌ 앱 폴더가 macOS 보호 폴더(데스크탑·문서·다운로드) 안에 있습니다: $ROOT" >&2
      echo "   launchd 서비스는 이 폴더를 읽을 수 없습니다(종료 코드 78). 보호 폴더 밖(예: ~/lawa)에 설치한 뒤 등록하세요." >&2; exit 1; } ;;
esac

if [[ $DRY == 1 ]]; then
  echo "미리보기만 만들었습니다 (등록 안 함):"; printf '  %s\n' "${FILES[@]}"; exit 0
fi

echo "1) 프런트엔드 운영 빌드"; (cd "$ROOT/frontend" && npm run build >>"$LOG_DIR/frontend.out.log" 2>&1)
echo "2) start.sh로 띄운 프로세스 중지"; "$ROOT/scripts/stop.sh" || true
echo "3) launchd 등록"
for f in "${FILES[@]}"; do
  label="$(basename "$f" .plist)"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$f"
  echo "  등록: $label"
done
if grep -qE '^DATABASE_URL=postgresql' "$ENV_PATH" 2>/dev/null; then
  echo "PostgreSQL을 쓰는 설정입니다. 재부팅 후에도 켜지도록: brew services start postgresql@17"
fi
echo "확인: scripts/launchd/status.sh · scripts/health-check.sh"
