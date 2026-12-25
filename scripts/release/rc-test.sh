#!/usr/bin/env bash
# Ops/dev separation PHASE 2: release-candidate tests on THIS Mac, fully apart from production.
#
#   scripts/release/rc-test.sh fresh   <package>                 new install → first account → meeting analysis → chat
#   scripts/release/rc-test.sh upgrade <old package> <package>   install old → make data → upgrade → nothing lost → works
#
# Isolation: installs under ~/Desktop/lawa-releases/rc-test/, databases lawa_rc_* on the DEVELOPMENT PostgreSQL
# (127.0.0.1:5433), ports 8102/3102 (fresh) and 8103/3103 (upgrade) on 127.0.0.1 only. install/upgrade and every
# app process run inside the no-network sandbox (scripts/offline/no-network.sb: only localhost). LLM calls go to the
# shared Ollama (127.0.0.1:11434) — refuses to start while production has a meeting analysis queued or running.
# Nothing in the production folder or the production database is written; databases and folders made here are kept.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/_testlib.sh"
AUDIO="${RC_AUDIO:-$ROOT/scripts/release/testdata/synth-meeting.wav}"
TEST_ROOT="$HOME/Desktop/lawa-releases/rc-test"

MODE="${1:?사용법: rc-test.sh fresh <패키지> | upgrade <이전 패키지> <패키지>}"
[[ -f "$AUDIO" ]] || die "합성 회의 음성이 없습니다: $AUDIO"
[[ -f "$ROOT/.env.dev" ]] || die ".env.dev 없음"

case "$MODE" in
  fresh)
    PKG="$(cd "${2:?패키지}" && pwd)"; T="$TEST_ROOT/fresh-$(basename "$PKG")-$TS"; BP=8102; FP=3102
    mkdir -p "$T"; exec > >(tee -a "$T/rc-test.log") 2>&1
    ops_busy && die "운영에서 회의 분석이 진행 중입니다. 끝난 뒤 다시 실행하세요."
    check_no_ops_change "$T/ops-before.txt"
    step "1) 시험 DB (개발 인스턴스 :5433)"; URL="$(make_db "lawa_rc_fresh_${TS//-/_}")"; write_env "$T/site.env" "$URL" $BP $FP lawa_rc_session
    step "2) 신규 설치 (네트워크 차단)"; sandbox-exec -f "$SB" "$PKG/install.sh" --target "$T/app" --env "$T/site.env"
    step "3) 시작 (네트워크 차단)"; start_app "$T/app" $BP $FP; health_line $BP
    step "4) 첫 계정 · 프로젝트 · 회의 분석 · 업무 · 문서 · 채팅 (프런트엔드 :$FP 경유)"
    rc=0; "$PY" "$HERE/rc_drive.py" e2e --base "http://127.0.0.1:$FP" --root "$T/app" --audio "$AUDIO" --secret "$T/secrets/admin.txt" --state "$T/state.json" --label fresh || rc=$?
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-after.json"
    stop_app "$T/app" $BP $FP
    check_no_ops_change "$T/ops-after.txt"; diff -q "$T/ops-before.txt" "$T/ops-after.txt" >/dev/null && echo "운영 DB 건수·파일 수: 변화 없음" || { echo "⚠️ 운영 쪽 수치가 달라졌습니다(운영 사용 중일 수 있음):"; diff "$T/ops-before.txt" "$T/ops-after.txt" || true; }
    step "결과: $([[ $rc == 0 ]] && echo 통과 || echo 실패) · 기록 $T"; exit $rc ;;
  upgrade)
    OLD="$(cd "${2:?이전 패키지}" && pwd)"; PKG="$(cd "${3:?패키지}" && pwd)"; T="$TEST_ROOT/upgrade-$(basename "$OLD")-to-$(basename "$PKG")-$TS"; BP=8103; FP=3103
    mkdir -p "$T"; exec > >(tee -a "$T/rc-test.log") 2>&1
    ops_busy && die "운영에서 회의 분석이 진행 중입니다. 끝난 뒤 다시 실행하세요."
    check_no_ops_change "$T/ops-before.txt"
    step "1) 시험 DB와 이전 버전 설치 ($(basename "$OLD"))"; URL="$(make_db "lawa_rc_upg_${TS//-/_}")"; write_env "$T/site.env" "$URL" $BP $FP
    sandbox-exec -f "$SB" "$OLD/install.sh" --target "$T/app" --env "$T/site.env"
    step "2) 이전 버전으로 데이터 만들기"; start_app "$T/app" $BP $FP; health_line $BP
    "$PY" "$HERE/rc_drive.py" e2e --base "http://127.0.0.1:$FP" --root "$T/app" --audio "$AUDIO" --secret "$T/secrets/admin.txt" --state "$T/state.json" --label "이전버전"
    stop_app "$T/app" $BP $FP
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-before.json"
    step "3) 업그레이드 (네트워크 차단)"; sandbox-exec -f "$SB" "$PKG/upgrade.sh" --target "$T/app" --yes
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-after-upgrade.json"
    rc=0; step "4) 업그레이드 직후 비교 (앱 시작 전)"; "$PY" "$HERE/rc_drive.py" compare "$T/db-before.json" "$T/db-after-upgrade.json" || rc=1
    step "5) 새 버전 시작 · 기존 세션 · 기록 · 파일 · 새 채팅"; start_app "$T/app" $BP $FP; health_line $BP
    "$PY" "$HERE/rc_drive.py" verify --base "http://127.0.0.1:$FP" --state "$T/state.json" --secret "$T/secrets/admin.txt" || rc=1
    stop_app "$T/app" $BP $FP
    "$PY" "$HERE/rc_drive.py" snapshot --env "$T/app/.env" --root "$T/app" --out "$T/db-final.json"
    "$PY" "$HERE/rc_drive.py" compare "$T/db-before.json" "$T/db-final.json" || echo "(새 채팅 등 사용으로 늘어난 건수는 정상)"
    check_no_ops_change "$T/ops-after.txt"; diff -q "$T/ops-before.txt" "$T/ops-after.txt" >/dev/null && echo "운영 DB 건수·파일 수: 변화 없음" || { echo "⚠️ 운영 쪽 수치가 달라졌습니다(운영 사용 중일 수 있음):"; diff "$T/ops-before.txt" "$T/ops-after.txt" || true; }
    step "결과: $([[ $rc == 0 ]] && echo 통과 || echo 실패) · 기록 $T"; exit $rc ;;
  *) die "fresh 또는 upgrade" ;;
esac
