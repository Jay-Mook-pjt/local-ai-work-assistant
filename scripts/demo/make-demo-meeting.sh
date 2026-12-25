#!/usr/bin/env bash
# Builds a demo meeting recording from a script with the Mac's built-in voices (macOS `say`, on this Mac only — no
# network). Only the natural Korean voice (Yuna) is recognised reliably — the robotic ones (Reed, Flo…) were dropped by
# speech recognition — so every speaker is Yuna with a different pitch/speed (ffmpeg) for speaker separation.
#   scripts/demo/make-demo-meeting.sh [script.txt] [output folder]
#   → <out>/demo-meeting.wav (16 kHz mono) and demo-meeting.m4a
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="${1:-$HERE/demo-meeting.txt}"; OUT="${2:-$HOME/Desktop/lawa-releases/demo}"
export PATH="/opt/homebrew/bin:$PATH"
# speaker → "say rate|pitch factor" (pitch < 1 = lower voice; tempo is corrected so the speed stays natural)
voice() { case "$1" in 이서연) echo "180|1.00";; 김민수) echo "170|0.78";; 박지영) echo "190|1.12";; *) return 1;; esac; }
mkdir -p "$OUT"; TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
ffmpeg -loglevel error -f lavfi -i anullsrc=r=16000:cl=mono -t 0.6 "$TMP/gap.wav"
: >"$TMP/list.txt"; n=0
while IFS='|' read -r who line; do
  [[ -z "$who" || "$who" == \#* ]] && continue
  v="$(voice "$who")" || { echo "알 수 없는 화자: $who" >&2; exit 1; }; n=$((n+1)); f="$TMP/$(printf %03d $n)"
  rate="${v%|*}"; pf="${v#*|}"
  say -v Yuna -r "$rate" -o "$f.aiff" "$line"
  sr="$(ffprobe -v error -show_entries stream=sample_rate -of default=nw=1:nk=1 "$f.aiff")"
  ffmpeg -loglevel error -i "$f.aiff" -af "asetrate=$(python3 -c "print(int($sr*$pf))"),aresample=$sr,atempo=$(python3 -c "print(round(1/$pf,4))")" -ar 16000 -ac 1 "$f.wav"
  printf "file '%s'\nfile '%s'\n" "$f.wav" "$TMP/gap.wav" >>"$TMP/list.txt"
done <"$SCRIPT"
ffmpeg -loglevel error -y -f concat -safe 0 -i "$TMP/list.txt" -ar 16000 -ac 1 "$OUT/demo-meeting.wav"
ffmpeg -loglevel error -y -i "$OUT/demo-meeting.wav" -c:a aac -b:a 64k "$OUT/demo-meeting.m4a"
cp "$SCRIPT" "$OUT/demo-meeting-script.txt"
echo "발화 $n개 · 길이 $(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$OUT/demo-meeting.wav" | cut -d. -f1)초 → $OUT"
