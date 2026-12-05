#!/usr/bin/env bash
# Ops/dev separation PHASE 2: NEW installation from this release package (no internet needed).
#
#   ./install.sh --target <empty or new folder> --env <settings file> [--import-ollama]
#
#   --env            the site's settings (.env format: DATABASE_URL, ports, SMTP …). Copied to <target>/.env (mode 600).
#                    Without it the package's .env.example is used (SQLite, ports 8000/3000).
#   --import-ollama  also copy the Ollama models into $OLLAMA_MODELS (default ~/.ollama/models); existing blobs are
#                    never overwritten. Without it the running Ollama is only checked.
#
# Does NOT start anything, register launchd services, create the database schema or the first account:
# the backend creates/migrates the schema when it starts, and the first account needs the one-time code in
# <target>/logs/setup-code.txt (shown on the login screen).
source "$(dirname "$0")/_release.sh"
TARGET=""; ENVFILE=""; IMPORT_OLLAMA=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --env) ENVFILE="$2"; shift 2 ;;
    --import-ollama) IMPORT_OLLAMA=1; shift ;;
    *) die "알 수 없는 옵션: $1" ;;
  esac
done
[[ -n "$TARGET" ]] || die "사용법: ./install.sh --target <폴더> --env <설정 파일> [--import-ollama]"
[[ -z "$ENVFILE" || -f "$ENVFILE" ]] || die "설정 파일이 없습니다: $ENVFILE"
if [[ -e "$TARGET" ]] && [[ -n "$(ls -A "$TARGET" 2>/dev/null)" ]]; then die "설치 폴더가 비어 있지 않습니다(덮어쓰지 않음): $TARGET — 업그레이드는 ./upgrade.sh"; fi

step "1) 패키지 확인"; verify_package
step "2) 필요한 프로그램 확인"; check_prereqs
step "3) 앱 파일 풀기 → $TARGET"
mkdir -p "$TARGET"; TARGET="$(cd "$TARGET" && pwd)"
tar -xzf "$PKG/app.tar.gz" -C "$TARGET"
tar -xzf "$PKG/frontend-runtime.tar.gz" -C "$TARGET"
mkdir -p "$TARGET/logs"
step "4) 설정 파일 → $TARGET/.env"
if [[ -n "$ENVFILE" ]]; then cp "$ENVFILE" "$TARGET/.env"; else cp "$TARGET/.env.example" "$TARGET/.env"; echo "  (설정 파일 없음: .env.example 사용)"; fi
chmod 600 "$TARGET/.env"
step "5) Python 가상환경 (패키지의 wheel만, 오프라인)"; make_venv "$TARGET" "$TARGET/backend/.venv"
step "6) 모델"
MODELS_DIR="$(envfile_val "$TARGET/.env" MODELS_DIR models)"; [[ "$MODELS_DIR" == /* ]] || MODELS_DIR="$TARGET/$MODELS_DIR"
install_stt_models "$MODELS_DIR"
if [[ $IMPORT_OLLAMA == 1 ]]; then PATH="$TARGET/backend/.venv/bin:$PATH" "$PKG/ollama-models.sh" import "$PKG/models/ollama" | tail -1; fi
check_ollama_models "$(envfile_val "$TARGET/.env" OLLAMA_BASE_URL http://127.0.0.1:11434)"
step "7) 프런트엔드"; ensure_frontend_build "$TARGET" "$TARGET/.env"
write_installed "$TARGET" install
step "✅ 설치 완료: lawa v$(mf version) ($(mf commit_short)) → $TARGET"
cat <<MSG
다음 단계:
  - 시작(직접): $TARGET/scripts/run-service.sh backend | worker | frontend  (각각 따로)
  - 상시 실행: $TARGET/scripts/launchd/install.sh   (같은 Mac에 다른 설치가 launchd에 있으면 LAWA_LABEL_PREFIX를 바꿉니다)
  - 첫 계정: 로그인 화면 → 설정 코드($TARGET/logs/setup-code.txt)
MSG
