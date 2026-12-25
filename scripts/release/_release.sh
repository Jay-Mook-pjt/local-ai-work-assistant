#!/usr/bin/env bash
# Ops/dev separation PHASE 2: shared helpers of the package tools (install/upgrade/rollback/verify).
# Lives at the top of a release package; needs only macOS tools (bash, shasum, tar, plutil) until the venv exists.
set -euo pipefail
PKG="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:$PATH" NEXT_TELEMETRY_DISABLED=1
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 PYANNOTE_METRICS_ENABLED=false

# Things an install keeps across upgrades and rollbacks (never moved, replaced or deleted by these tools).
DATA_ENTRIES=(".env" ".env.*" "database" "storage" "logs" "models" "wheelhouse" ".previous" ".git" ".claude" "INSTALLED.json")

step() { echo "[$(date +%H:%M:%S)] $*"; }
die() { echo "❌ $*" >&2; exit 1; }
mf() { plutil -extract "$1" raw -o - "${2:-$PKG/MANIFEST.json}" 2>/dev/null; }   # mf version → 1.1.0

is_data_entry() {  # <name> → 0 if it is kept data
  local n="$1" pat
  for pat in "${DATA_ENTRIES[@]}"; do
    # shellcheck disable=SC2053
    [[ "$n" == $pat ]] && return 0
  done
  return 1
}

envfile_val() {  # <env file> <KEY> [default]
  local v=""
  [[ -f "$1" ]] && v="$(grep -E "^$2=" "$1" | tail -1 | cut -d= -f2- || true)"
  echo "${v:-${3:-}}"
}

check_prereqs() {
  local miss=()
  command -v uv >/dev/null || miss+=("uv")
  command -v node >/dev/null || miss+=("node (22)")
  command -v ffmpeg >/dev/null || miss+=("ffmpeg")
  command -v ollama >/dev/null || miss+=("ollama")
  [[ ${#miss[@]} -eq 0 ]] || die "필요한 프로그램이 없습니다: ${miss[*]} (docs/OFFLINE.md 6-3)"
  [[ "$(node --version)" == v22.* ]] || die "Node 22가 필요합니다 (지금 $(node --version))"
  UV_OFFLINE=1 uv python find 3.12 >/dev/null 2>&1 || die "uv가 관리하는 Python 3.12가 없습니다 (uv python install 3.12, 또는 반입한 런타임)"
}

verify_package() {
  [[ -f "$PKG/SHA256SUMS" && -f "$PKG/MANIFEST.json" ]] || die "패키지가 아닙니다: $PKG"
  (cd "$PKG" && shasum -a 256 -c --quiet SHA256SUMS) || die "패키지 파일이 손상되었거나 바뀌었습니다 (SHA256SUMS 불일치)"
  echo "  SHA256SUMS: 파일 $(wc -l <"$PKG/SHA256SUMS" | tr -d ' ')개 일치 · v$(mf version) ($(mf commit_short))"
}

make_venv() {  # <app root> <venv dir>
  (cd "$1/backend" && UV_OFFLINE=1 uv venv -q -p 3.12 "$2" \
    && uv pip install -q -p "$2/bin/python" --offline --no-index --find-links "$PKG/wheelhouse" -r requirements.lock.txt)
}

install_stt_models() {  # <models dir>
  local dest="$1" m
  mkdir -p "$dest"
  for m in "$PKG"/models/stt/*/; do
    m="$(basename "$m")"
    if [[ -d "$dest/$m" ]]; then
      if diff -rq "$PKG/models/stt/$m" "$dest/$m" >/dev/null; then echo "  STT 모델 $m: 같은 파일이 이미 있음"
      else echo "  ⚠️ STT 모델 $m: 다른 내용이 이미 있어 그대로 둡니다 ($dest/$m)"; fi
    else
      cp -Rc "$PKG/models/stt/$m" "$dest/$m" 2>/dev/null || cp -R "$PKG/models/stt/$m" "$dest/$m"
      echo "  STT 모델 $m: 설치"
    fi
  done
}

check_ollama_models() {  # warns (does not fail) when a required model is missing in the running Ollama
  local url="$1" tags name
  tags="$(curl -fsS -m 5 "$url/api/tags" 2>/dev/null || true)"
  [[ -n "$tags" ]] || { echo "  ⚠️ Ollama($url)가 응답하지 않습니다. 시작 후 'ollama list'로 모델을 확인하세요."; return 0; }
  for name in $(plutil -extract models.ollama json -o - "$PKG/MANIFEST.json" | grep -oE '"name":"[^"]+"' | cut -d'"' -f4); do
    [[ "$name" == *:* ]] || name="$name:latest"
    if grep -q "\"name\":\"$name\"" <<<"$tags"; then echo "  Ollama 모델 $name: 있음"
    else echo "  ⚠️ Ollama 모델 $name: 없음 → ./install.sh --import-ollama 또는 ./ollama-models.sh import models/ollama"; fi
  done
}

frontend_settings() {  # <app root> <env file> → "backend_url cookie" the Next.js server will use
  local host port cookie
  host="$(envfile_val "$2" BACKEND_HOST 127.0.0.1)"; port="$(envfile_val "$2" BACKEND_PORT 8000)"
  cookie="$(envfile_val "$2" SESSION_COOKIE_NAME lawa_session)"
  echo "http://$host:$port $cookie"
}

ensure_frontend_build() {  # <app root> <env file>: rebuilds (offline) when the target's settings differ from the package build
  local root="$1" env="$2" want url cookie
  read -r url cookie <<<"$(frontend_settings "$root" "$env")"
  want="$(mf frontend_build.backend_url) $(mf frontend_build.session_cookie_name)"
  if [[ "$url $cookie" == "$want" ]]; then
    echo "  프런트엔드: 패키지 빌드 그대로 사용 (백엔드 $url)"
  else
    echo "  프런트엔드: 설정이 패키지 빌드($want)와 달라 다시 빌드합니다 (백엔드 $url, 쿠키 $cookie, 네트워크 불필요)"
    (cd "$root/frontend" && env -u NEXT_PUBLIC_APP_ENV BACKEND_URL="$url" SESSION_COOKIE_NAME="$cookie" npx next build) >"$root/logs/frontend-build.log" 2>&1 \
      || { tail -20 "$root/logs/frontend-build.log" >&2; die "프런트엔드 빌드 실패 (logs/frontend-build.log)"; }
  fi
}

write_installed() {  # <root> <action> [previous json file]
  local root="$1" action="$2" prev="${3:-}"
  "$root/backend/.venv/bin/python" - "$PKG/MANIFEST.json" "$root/INSTALLED.json" "$action" "$PKG" "$prev" <<'PY'
import json, sys
from datetime import datetime
man, out, action, pkg, prev = sys.argv[1:6]
m = json.load(open(man))
rec = {k: m[k] for k in ("version", "tag", "commit", "commit_short", "migrations", "rollback", "frontend_build")}
rec.update(action=action, package=pkg, at=datetime.now().astimezone().isoformat(timespec="seconds"))
if prev:
    try:
        rec["previous"] = json.load(open(prev))
        rec["previous"].pop("previous", None)
    except (OSError, ValueError):
        rec["previous"] = None
json.dump(rec, open(out, "w"), ensure_ascii=False, indent=2)
PY
}

running_on() {  # <port> → 0 if something listens on 127.0.0.1/any:<port>
  lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}
