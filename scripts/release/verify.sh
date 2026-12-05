#!/usr/bin/env bash
# Ops/dev separation PHASE 2: checks every file of this release package against SHA256SUMS (and the Ollama blobs
# against their own sha256 names). Changes nothing. Run it after copying the package to another Mac.
source "$(dirname "$0")/_release.sh"
verify_package
PATH="$(command -v python3 >/dev/null && dirname "$(command -v python3)"):$PATH" "$PKG/ollama-models.sh" verify "$PKG/models/ollama" | tail -1
echo "✅ 패키지 정상: lawa v$(mf version) ($(mf tag), $(mf commit_short)) · 되돌리기 분류: $(mf rollback)"
