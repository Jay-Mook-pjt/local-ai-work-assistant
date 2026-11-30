#!/usr/bin/env bash
# SI-L: stops and unregisters the kr.lawa.* launchd services and removes ONLY their plist files.
# Data, logs and backups are not touched. Start again by hand with scripts/start.sh.
set -euo pipefail
source "$(dirname "$0")/../_common.sh"
PREFIX="${LAWA_LABEL_PREFIX:-kr.lawa}"
for s in backup frontend worker backend; do
  label="$PREFIX.$s"; f="$HOME/Library/LaunchAgents/$label.plist"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null && echo "중지: $label" || echo "등록 안 됨: $label"
  [[ -f "$f" ]] && rm "$f" && echo "  삭제: $f"
done
