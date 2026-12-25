#!/usr/bin/env bash
# Ops/dev separation PHASE 4 prep (D3 = launchd): rehearses the production switch from `start.sh dev` to launchd on the
# PHASE 3 rehearsal copy (already restored by rehearse.sh, currently on the new release, stopped).
#
#   scripts/release/rehearse-launchd.sh <rehearsal dir> <old package> <new package>
#
# Uses its own launchd labels (kr.lawa.rh.*, never kr.lawa.*) and the copy's ports 8104/3104. The launchd services
# themselves cannot run in the no-network sandbox; the copy's settings have no SMTP, LLM_ALLOW_CLOUD=false, Ollama on
# localhost and telemetry off. Every other step (rollback/upgrade/dev start) runs in the sandbox as before.
#   L0 back to the old release, started like production today (start.sh dev) → baseline
#   L1 the PHASE 4 sequence, timed: stop.sh → upgrade.sh → launchd/install.sh → healthy
#   L2 checks (version, rows, screens, files, production mode, services under launchd)
#   L3 KeepAlive: a killed worker/backend comes back      L4 the 03:00 backup job, run once now
#   L5 rollback under launchd, timed: uninstall.sh → rollback.sh → start.sh dev → healthy; same screens/files as L0
#   L6 leave the copy on the new release, stopped, no kr.lawa.rh.* left registered
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/_testlib.sh"
RH="$(cd "${1:?리허설 폴더}" && pwd)"; OLD="$(cd "${2:?이전 패키지}" && pwd)"; NEW="$(cd "${3:?새 패키지}" && pwd)"
APP="$RH/app"; BP=8104; FP=3104
export LAWA_LABEL_PREFIX="kr.lawa.rh"; export APP_ENV_FILE=.env
DOM="gui/$(id -u)"
[[ -f "$APP/INSTALLED.json" && -f "$RH/secrets/rhadmin.txt" ]] || die "rehearse.sh로 만든 리허설 폴더가 아닙니다"
[[ "$(plutil -extract version raw -o - "$APP/INSTALLED.json")" == "$(plutil -extract version raw -o - "$NEW/MANIFEST.json")" ]] || die "사본이 새 버전 상태가 아닙니다"
launchctl list | grep -q "kr\.lawa\.rh\." && die "kr.lawa.rh.* 가 이미 등록되어 있습니다"
exec > >(tee -a "$RH/launchd-rehearsal.log") 2>&1
D="$RH/checks-launchd"; mkdir -p "$D"
printf 'stage\tseconds\tresult\n' >"$RH/results-launchd.tsv"
T_START=0
t0() { T_START=$(date +%s); }
rec() { printf '%s\t%s\t%s\n' "$1" "$(( $(date +%s) - T_START ))" "$2" >>"$RH/results-launchd.tsv"; echo "  ⏱ $1: $(( $(date +%s) - T_START ))초 · $2"; }
RC=0
chk() { if "$@"; then echo "  ✓"; else echo "  ✗ 실패: ${*: -3}"; RC=1; fi; }
drive() { "$PY" "$HERE/rc_drive.py" "$@"; }
screens() { drive screens --base "http://127.0.0.1:$FP" --secret "$RH/secrets/rhadmin.txt" --out "$D/$1-screens.json"; }
filecheck() { drive files --env "$APP/.env" --root "$APP" --out "$D/$1-files.json"; }
rows() { drive snapshot --env "$APP/.env" --root "$APP" --out "$D/$1-rows.json" >/dev/null; }
version_is() { local v; v="$(curl -fsS -m 5 "http://127.0.0.1:$BP/api/health" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("version"))')"; echo "  health version: $v (기대 $1)"; [[ "$v" == "$1" ]]; }
wait_up() {  # health + /login through Next, up to 180 s (next dev compiles on first request)
  local i; for i in $(seq 1 90); do
    curl -fsS -m 2 "http://127.0.0.1:$BP/api/health" >/dev/null 2>&1 && curl -fsS -m 30 -o /dev/null "http://127.0.0.1:$FP/login" 2>/dev/null && return 0
    sleep 2; done; return 1
}
svc_pid() { launchctl print "$DOM/$LAWA_LABEL_PREFIX.$1" 2>/dev/null | awk -F'= ' '/^\tpid = /{print $2; exit}'; }
devstart() { (cd "$APP" && BACKEND_URL="http://127.0.0.1:$BP" sandbox-exec -f "$SB" "$APP/scripts/start.sh" dev >/dev/null); }
devstop() { (cd "$APP" && "$APP/scripts/stop.sh" >/dev/null) || true; }
nothing_left() { [[ -z "$(app_pids "$APP")" ]] && ! lsof -nP -iTCP:$BP -iTCP:$FP -sTCP:LISTEN >/dev/null 2>&1; }
lcleanup() {  # always: unregister kr.lawa.rh.*, stop anything of the copy
  (cd "$APP" && "$APP/scripts/launchd/uninstall.sh" >/dev/null 2>&1) || true
  devstop; for p in $(app_pids "$APP"); do kill "$p" 2>/dev/null || true; done
}
trap 'lcleanup; cleanup' EXIT

"$ROOT/scripts/release/ops-snapshot.sh" >"$RH/ops-before-launchd.txt"

step "L0) 운영과 같은 상태 만들기: 이전 버전 + start.sh dev"; t0
sandbox-exec -f "$SB" "$NEW/rollback.sh" --target "$APP" --yes | grep -E "되돌리기|✅"
devstart; chk wait_up; chk version_is None
chk screens L0; chk filecheck L0; rows L0
rec L0 "이전 버전 개발 모드 기준"

step "L1) PHASE 4 순서: stop.sh → upgrade.sh → launchd/install.sh (중단 시간)"; t0
devstop; chk nothing_left
sandbox-exec -f "$SB" "$NEW/upgrade.sh" --target "$APP" --yes | grep -E "현재:|백업:|storage:|✅"
rows L1
(cd "$APP" && "$APP/scripts/launchd/install.sh") | sed 's/^/  /'
chk wait_up
rec L1 "중지 → 업그레이드 → launchd 등록 → 정상 응답"

step "L2) launchd 운영 모드 확인"
chk version_is "$(plutil -extract version raw -o - "$NEW/MANIFEST.json")"
(cd "$APP" && "$APP/scripts/launchd/status.sh") | sed 's/^/  /'
for s in backend worker frontend; do chk test -n "$(svc_pid $s)"; done
BPID="$(svc_pid backend)"; FPID="$(svc_pid frontend)"
echo "  backend: $(ps -o command= -p "$BPID" | cut -c1-110)"; chk bash -c "! ps -o command= -p $BPID | grep -q -- --reload"
chk bash -c "pgrep -P $FPID -f 'next start' >/dev/null || ps -o command= -p $FPID | grep -q 'next start'"
chk bash -c "! lsof -nP -iTCP:$BP -sTCP:LISTEN | grep -v 127.0.0.1 | grep -q LISTEN"
chk drive compare "$D/L0-rows.json" "$D/L1-rows.json"
chk screens L2; chk drive same "$D/L0-screens.json" "$D/L2-screens.json"
chk filecheck L2; chk drive same "$D/L0-files.json" "$D/L2-files.json"

step "L3) 자동 재시작 (KeepAlive)"
for s in worker backend; do
  old="$(svc_pid $s)"; [[ -n "$old" ]] || { echo "  ✗ $s 실행 중 아님"; RC=1; continue; }; kill -9 "$old"; new=""
  for _ in $(seq 1 20); do sleep 1; new="$(svc_pid $s)"; [[ -n "$new" && "$new" != "$old" ]] && break; done
  echo "  $s: pid $old 강제 종료 → 새 pid ${new:-없음}"; chk test -n "$new" -a "$new" != "$old"
done
chk wait_up

step "L4) 정기 백업 작업(03:00)을 지금 한 번 실행"
launchctl kickstart "$DOM/$LAWA_LABEL_PREFIX.backup"
for _ in $(seq 1 60); do sleep 1; launchctl print "$DOM/$LAWA_LABEL_PREFIX.backup" | grep -q "state = running" || break; done
tail -n 1 "$APP/logs/backup.out.log" | sed 's/^/  /'
chk bash -c "launchctl print $DOM/$LAWA_LABEL_PREFIX.backup | grep -q 'last exit code = 0'"
chk bash -c "ls '$APP/database/backups' | grep -q -- '-daily-' && ls '$APP/database/backups' | grep -q -- '-upgrade-'"

step "L5) launchd 상태에서 되돌리기: uninstall.sh → rollback.sh → start.sh dev"; t0
(cd "$APP" && "$APP/scripts/launchd/uninstall.sh") | sed 's/^/  /'
sleep 2; chk nothing_left
chk bash -c "! ls ~/Library/LaunchAgents | grep -q '^kr\.lawa\.rh\.'"
sandbox-exec -f "$SB" "$NEW/rollback.sh" --target "$APP" --yes | grep -E "되돌리기|✅"
devstart; chk wait_up
rec L5 "launchd 해제 → 앱만 되돌리기 → 개발 모드 시작 → 정상 응답"
chk version_is None
chk screens L5; chk drive same "$D/L0-screens.json" "$D/L5-screens.json"
chk filecheck L5; chk drive same "$D/L0-files.json" "$D/L5-files.json"
devstop

step "L6) 사본을 새 버전(중지 상태)으로 돌려 둠"
sandbox-exec -f "$SB" "$NEW/upgrade.sh" --target "$APP" --yes | grep -E "✅"
chk nothing_left; chk bash -c "! launchctl list | grep -q 'kr\.lawa\.rh\.'"

"$ROOT/scripts/release/ops-snapshot.sh" >"$RH/ops-after-launchd.txt"
if diff -q "$RH/ops-before-launchd.txt" "$RH/ops-after-launchd.txt" >/dev/null; then echo "운영 DB 건수·파일 수: 변화 없음"; else echo "⚠️ 운영 수치 변화(운영 사용 중일 수 있음):"; diff "$RH/ops-before-launchd.txt" "$RH/ops-after-launchd.txt" || true; fi
column -t -s $'\t' "$RH/results-launchd.tsv"
step "launchd 리허설 결과: $([[ $RC == 0 ]] && echo 통과 || echo '실패 항목 있음') · 기록 $RH"
exit $RC
