#!/usr/bin/env bash
# Ops/dev separation PHASE 1: stops the development copy (its pid files are in this folder's logs/run/).
#   scripts/dev/stop-dev.sh [--with-db]   also stops the development PostgreSQL
source "$(dirname "$0")/_dev.sh"
"$ROOT/scripts/stop.sh"
[[ "${1:-}" == "--with-db" ]] && "$ROOT/scripts/dev/pg.sh" stop
exit 0
