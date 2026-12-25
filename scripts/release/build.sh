#!/usr/bin/env bash
# Ops/dev separation PHASE 2: builds a release package from a git TAG (never from the working tree).
#
#   scripts/release/build.sh <tag> [--out DIR] [--prev <tag>]
#       e.g. scripts/release/build.sh v1.1.0-rc.1            → ~/Desktop/lawa-releases/lawa-v1.1.0-rc.1/
#
# The package holds everything a Mac mini without internet needs (see docs/ops-dev/PHASE2-release.md):
#   app.tar.gz               source of the tag (git archive) + VERSION + RELEASE_COMMIT
#   frontend-runtime.tar.gz  frontend/node_modules + the production build (.next, without its cache)
#   wheelhouse/              exactly the wheels of backend/requirements.lock.txt
#   models/stt/              STT and speaker-diarization model folders
#   models/ollama/           the Ollama models the app uses (manifests + blobs, sha256-checked)
#   install.sh upgrade.sh rollback.sh verify.sh _release.sh   (the packaging tools of THIS checkout)
#   MANIFEST.json RELEASE.md SHA256SUMS
#
# Read-only inputs (never modified): this checkout's git objects, the wheelhouse, node_modules and models of
# PROD_ROOT (the production folder, from .env.dev) and ~/.ollama/models. The frontend is built inside the package
# staging folder with the network blocked (scripts/offline/no-network.sb), so the build itself is offline.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:$PATH" NEXT_TELEMETRY_DISABLED=1

TAG="${1:?사용법: build.sh <tag> [--out DIR] [--prev <tag>]}"; shift
OUT_ROOT="$HOME/Desktop/lawa-releases"; PREV=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT_ROOT="$2"; shift 2 ;;
    --prev) PREV="$2"; shift 2 ;;
    *) echo "알 수 없는 옵션: $1" >&2; exit 2 ;;
  esac
done

envval() { [[ -f "$ROOT/.env.dev" ]] && grep -E "^$1=" "$ROOT/.env.dev" | tail -1 | cut -d= -f2- || true; }
PROD_ROOT="${PROD_ROOT:-$(envval PROD_ROOT)}"
WHEELHOUSE="${WHEELHOUSE:-$PROD_ROOT/wheelhouse}"
NODE_MODULES_SRC="${NODE_MODULES_SRC:-$ROOT/frontend/node_modules}"
STT_MODELS_SRC="${STT_MODELS_SRC:-$PROD_ROOT/models}"
OLLAMA_SRC="${OLLAMA_MODELS:-$HOME/.ollama/models}"
OLLAMA_REQUIRED=(qwen3:14b bge-m3)        # llm_model and embedding_model defaults (backend/app/config.py)
STT_REQUIRED=(whisper-large-v3-turbo speaker-diarization-community-1)
PY="$ROOT/backend/.venv/bin/python"

COMMIT="$(git -C "$ROOT" rev-parse --verify "refs/tags/$TAG^{commit}" 2>/dev/null)" || { echo "❌ 태그가 없습니다: $TAG" >&2; exit 1; }
SHORT="${COMMIT:0:7}"
if [[ -z "$PREV" ]]; then PREV="$(git -C "$ROOT" describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-rc*' "$COMMIT^" 2>/dev/null || true)"; fi
PKG="$OUT_ROOT/lawa-$TAG"
[[ -e "$PKG" ]] && { echo "❌ 이미 있습니다(덮어쓰지 않음): $PKG" >&2; exit 1; }
for d in "$WHEELHOUSE" "$NODE_MODULES_SRC" "$STT_MODELS_SRC" "$OLLAMA_SRC"; do [[ -d "$d" ]] || { echo "❌ 없음: $d" >&2; exit 1; }; done

STAGE="$OUT_ROOT/.staging-$TAG-$$"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/pkg" "$STAGE/build"
P="$STAGE/pkg"
step() { echo "[$(date +%H:%M:%S)] $*"; }

step "1) 소스: $TAG ($SHORT) → app.tar.gz"
git -C "$ROOT" archive --format=tar "$COMMIT" | tar -x -C "$STAGE/build"
A="$STAGE/build"
VERSION="$(cat "$A/VERSION" 2>/dev/null || true)"; [[ -n "$VERSION" ]] || VERSION="${TAG#v}"; VERSION="${VERSION%%-rc*}"
echo "$VERSION" >"$A/VERSION"
echo "$SHORT" >"$A/RELEASE_COMMIT"
COPYFILE_DISABLE=1 tar -czf "$P/app.tar.gz" -C "$A" .

step "2) 프런트엔드 운영 빌드 (네트워크 차단 상태)"
LOCK_TAG="$(shasum -a 256 "$A/frontend/package-lock.json" | cut -d' ' -f1)"
LOCK_SRC="$(shasum -a 256 "$NODE_MODULES_SRC/../package-lock.json" | cut -d' ' -f1)"
[[ "$LOCK_TAG" == "$LOCK_SRC" ]] || { echo "❌ node_modules가 태그의 package-lock.json과 다릅니다 ($NODE_MODULES_SRC)" >&2; exit 1; }
cp -Rc "$NODE_MODULES_SRC" "$A/frontend/node_modules"
BUILD_BACKEND_URL="http://127.0.0.1:8000"; BUILD_COOKIE="lawa_session"     # the production defaults
(cd "$A/frontend" && env -u NEXT_PUBLIC_APP_ENV -u NEXT_PUBLIC_MAX_UPLOAD_MB BACKEND_URL="$BUILD_BACKEND_URL" SESSION_COOKIE_NAME="$BUILD_COOKIE" \
  sandbox-exec -f "$ROOT/scripts/offline/no-network.sb" npx next build) >"$STAGE/frontend-build.log" 2>&1 \
  || { tail -30 "$STAGE/frontend-build.log" >&2; echo "❌ 프런트엔드 빌드 실패" >&2; exit 1; }
[[ -f "$A/frontend/.next/BUILD_ID" ]] || { echo "❌ .next/BUILD_ID 없음" >&2; exit 1; }
COPYFILE_DISABLE=1 tar -czf "$P/frontend-runtime.tar.gz" -C "$A" --exclude 'frontend/.next/cache' frontend/node_modules frontend/.next

step "3) wheelhouse (requirements.lock.txt의 wheel만)"
mkdir -p "$P/wheelhouse"
"$PY" "$HERE/release_meta.py" wheels "$A/backend/requirements.lock.txt" "$WHEELHOUSE" "$P/wheelhouse"

step "4) 모델: STT·화자 분리 → models/stt, Ollama → models/ollama"
mkdir -p "$P/models/stt"
for m in "${STT_REQUIRED[@]}"; do
  [[ -d "$STT_MODELS_SRC/$m" ]] || { echo "❌ 모델 폴더 없음: $STT_MODELS_SRC/$m" >&2; exit 1; }
  cp -Rc "$STT_MODELS_SRC/$m" "$P/models/stt/$m"
done
OLLAMA_MODELS="$OLLAMA_SRC" PATH="$(dirname "$PY"):$PATH" "$ROOT/scripts/offline/ollama-models.sh" export "$P/models/ollama" "${OLLAMA_REQUIRED[@]}" | tail -1

step "5) 설치 도구 · MANIFEST · RELEASE.md"
for f in install.sh upgrade.sh rollback.sh verify.sh _release.sh; do cp "$HERE/$f" "$P/$f"; chmod 755 "$P/$f"; done
cp "$ROOT/scripts/offline/ollama-models.sh" "$P/ollama-models.sh"; chmod 755 "$P/ollama-models.sh"
TOOLS_COMMIT="$(git -C "$ROOT" rev-parse --short=7 HEAD)$( [[ -n "$(git -C "$ROOT" status --porcelain -uno -- scripts/release scripts/offline)" ]] && echo '+수정' || true)"
OLLAMA_SERVER="$(curl -fsS -m 3 http://127.0.0.1:11434/api/version 2>/dev/null | sed -E 's/.*"version":"([^"]+)".*/\1/' || echo unknown)"
"$PY" "$HERE/release_meta.py" manifest \
  --pkg "$P" --app "$A" --repo "$ROOT" --tag "$TAG" --commit "$COMMIT" --version "$VERSION" --prev "$PREV" \
  --tools-commit "$TOOLS_COMMIT" --build-backend-url "$BUILD_BACKEND_URL" --build-cookie "$BUILD_COOKIE" \
  --python "$("$PY" -c 'import platform; print(platform.python_version())')" --node "$(node --version)" \
  --ollama "$OLLAMA_SERVER" --pg "$(/opt/homebrew/opt/postgresql@17/bin/pg_dump --version | awk '{print $3}')" \
  --ollama-models "${OLLAMA_REQUIRED[*]}" --stt-models "${STT_REQUIRED[*]}"

step "6) SHA256SUMS"
(cd "$P" && find . -type f ! -name SHA256SUMS ! -name '.DS_Store' | LC_ALL=C sort | sed 's|^\./||' | tr '\n' '\0' | xargs -0 shasum -a 256 >SHA256SUMS)
mkdir -p "$OUT_ROOT"
mv "$P" "$PKG"
cp "$STAGE/frontend-build.log" "$PKG/../lawa-$TAG.frontend-build.log"
step "완료: $PKG ($(du -sh "$PKG" | cut -f1), 파일 $(wc -l <"$PKG/SHA256SUMS" | tr -d ' ')개)"
