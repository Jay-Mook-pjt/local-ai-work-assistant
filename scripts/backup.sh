#!/usr/bin/env bash
# SI-L: a backup now, the same as the daily one (kept as -daily-; the oldest beyond 30 daily backups are removed).
# For a backup that is never removed, use the admin screen's ‘지금 백업’.
source "$(dirname "$0")/_common.sh"
cd "$ROOT/backend" && exec .venv/bin/python -m app.ops.backup --label daily --keep "${BACKUP_KEEP:-30}"
