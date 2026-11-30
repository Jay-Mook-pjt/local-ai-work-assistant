#!/usr/bin/env bash
# SI-L: state of the kr.lawa.* launchd services (running pid, last exit code).
source "$(dirname "$0")/../_common.sh"
PREFIX="${LAWA_LABEL_PREFIX:-kr.lawa}"
for s in backend worker frontend backup; do
  label="$PREFIX.$s"
  if out="$(launchctl print "gui/$(id -u)/$label" 2>/dev/null)"; then
    state="$(awk -F'= ' '/^\tstate = /{print $2; exit}' <<<"$out")"
    pid="$(awk -F'= ' '/^\tpid = /{print $2; exit}' <<<"$out")"
    last="$(awk -F'= ' '/last exit code = /{print $2; exit}' <<<"$out")"
    printf '%-22s %-10s pid=%-7s 마지막 종료=%s\n' "$label" "${state:-?}" "${pid:--}" "${last:--}"
  else
    printf '%-22s 등록 안 됨\n' "$label"
  fi
done
