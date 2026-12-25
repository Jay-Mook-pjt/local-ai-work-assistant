#!/usr/bin/env bash
# Ops/dev separation: READ-ONLY numbers of the production install (row counts of key tables, storage file count),
# to show a test changed nothing there. Read-only transaction; no password is printed.
#   scripts/release/ops-snapshot.sh            → counts
#   scripts/release/ops-snapshot.sh --busy     → number of production meeting analyses pending/running
#   scripts/release/ops-snapshot.sh --all      → row count of EVERY table + storage file count (before/after PHASE 4: diff the two)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
P="$(grep -E '^PROD_ROOT=' "$ROOT/.env.dev" | cut -d= -f2-)"
[[ -n "$P" && -f "$P/.env" ]] || { echo "PROD_ROOT/.env 없음" >&2; exit 1; }
URL=$(grep -E '^DATABASE_URL=' "$P/.env" | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/+psycopg//')
q() { /opt/homebrew/opt/postgresql@17/bin/psql "$URL" -w -X -A -t -F' ' -c "set default_transaction_read_only=on" -c "$1" | grep -v '^SET'; }
if [[ "${1:-}" == "--busy" ]]; then
  # meeting analyses move through PENDING → PREPROCESSING → TRANSCRIBING → … so count everything that has not ended
  q "select (select count(*) from jobs where status not in ('COMPLETED','FAILED','CANCELLED'))
          + (select count(*) from background_jobs where status not in ('COMPLETED','FAILED','CANCELLED'))
          + (select count(*) from chat_messages where status='PENDING')"
  exit 0
fi
if [[ "${1:-}" == "--all" ]]; then
  q "select table_name||'='||(xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text
     from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by table_name"
  echo "storage_files=$(find "$P/storage" -type f | wc -l | tr -d ' ')"
  exit 0
fi
q "select string_agg(t||'='||n, ' ') from (
 select 'meetings' t,count(*) n from meetings union all select 'jobs',count(*) from jobs union all select 'bg_jobs',count(*) from background_jobs
 union all select 'action_items',count(*) from action_items union all select 'chat_sessions',count(*) from chat_sessions
 union all select 'chat_messages',count(*) from chat_messages union all select 'users',count(*) from users
 union all select 'projects',count(*) from projects union all select 'documents',count(*) from documents) x"
echo "storage_files=$(find "$P/storage" -type f | wc -l | tr -d ' ')"
