"""Ops/dev separation PHASE 2: helpers for scripts/release/build.sh (standard library only).

    release_meta.py wheels <requirements.lock.txt> <wheelhouse> <dest>   copy exactly the locked wheels (fail if one is missing)
    release_meta.py manifest --pkg … --app … --repo … --tag … …           write MANIFEST.json and RELEASE.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

MIGRATION_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.py$")
SCHEMA_PATHS = ["backend/app/models", "backend/migrations", "backend/app/db"]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def wheels(lock: Path, src: Path, dest: Path) -> int:
    wanted: dict[tuple[str, str], str] = {}
    for line in lock.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)(\[[^\]]*\])?==([^\s;]+).*", line)
        if not m:
            print(f"❌ 해석할 수 없는 줄: {line}", file=sys.stderr)
            return 1
        wanted[(_norm(m.group(1)), m.group(3))] = line
    found: set[tuple[str, str]] = set()
    n = 0
    for whl in sorted(src.glob("*.whl")):
        parts = whl.name.split("-")
        key = (_norm(parts[0]), parts[1])
        if key in wanted:
            shutil.copy2(whl, dest / whl.name)
            found.add(key)
            n += 1
    missing = [wanted[k] for k in wanted if k not in found]
    if missing:
        print("❌ wheelhouse에 없는 패키지: " + ", ".join(missing), file=sys.stderr)
        return 1
    print(f"  wheel {n}개 (고정 패키지 {len(wanted)}개)")
    return 0


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603, S607


def _migrations_at(repo: Path, ref: str) -> list[str]:
    if not ref:
        return []
    out = _git(repo, "ls-tree", "--name-only", f"{ref}:backend/migrations")
    return sorted(n for n in out.splitlines() if MIGRATION_RE.match(n))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _dir_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def manifest(a: argparse.Namespace) -> int:
    pkg, app, repo = Path(a.pkg), Path(a.app), Path(a.repo)
    migs = sorted(n.name for n in (app / "backend/migrations").glob("*.py") if MIGRATION_RE.match(n.name))
    prev_migs = _migrations_at(repo, a.prev)
    new_migs = [m for m in migs if m not in prev_migs]
    rng = f"{a.prev}..{a.commit}" if a.prev else a.commit
    schema_files = _git(repo, "diff", "--name-only", rng, "--", *SCHEMA_PATHS).splitlines() if a.prev else []
    changes = _git(repo, "log", "--no-merges", "--format=%h %s", rng).splitlines()
    ollama = []
    reg = pkg / "models/ollama/manifests/registry.ollama.ai"
    for name in a.ollama_models.split():
        model, _, tag = name.partition(":")
        mpath = reg / ("library/" + model if "/" not in model else model) / (tag or "latest")
        man = json.loads(mpath.read_text())
        ollama.append({
            "name": name,
            "manifest_sha256": _sha(mpath),
            "size": man["config"].get("size", 0) + sum(layer.get("size", 0) for layer in man["layers"]),
            "blobs": [man["config"]["digest"]] + [layer["digest"] for layer in man["layers"]],
        })
    stt = [{"name": n, "files": sum(1 for f in (pkg / "models/stt" / n).rglob("*") if f.is_file()), "size": _dir_size(pkg / "models/stt" / n)}
           for n in a.stt_models.split()]
    m = {
        "format": 1,
        "product": "lawa",
        "version": a.version,
        "tag": a.tag,
        "commit": a.commit,
        "commit_short": a.commit[:7],
        "previous_tag": a.prev or None,
        "built_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "packaging_tools_commit": a.tools_commit,
        "migrations": {"all": migs, "latest": int(migs[-1][:4]) if migs else 0, "new_since_previous": new_migs},
        "schema_changed_since_previous": schema_files,
        # an app-only rollback (old code, same database) is safe only when the release did not change the schema
        "rollback": "db_restore" if (new_migs or schema_files) else "app_only",
        "requirements_lock_sha256": _sha(app / "backend/requirements.lock.txt"),
        "package_lock_sha256": _sha(app / "frontend/package-lock.json"),
        "frontend_build": {"backend_url": a.build_backend_url, "session_cookie_name": a.build_cookie, "next_public_app_env": "",
                           "build_id": (app / "frontend/.next/BUILD_ID").read_text().strip()},
        "runtime": {"python": a.python, "node": a.node, "ollama_server_at_build": a.ollama, "postgresql_client": a.pg,
                    "platform": "macOS arm64 (Apple Silicon)"},
        "models": {"ollama": ollama, "stt": stt},
        "changes": changes,
    }
    (pkg / "MANIFEST.json").write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n")
    (pkg / "RELEASE.md").write_text(_release_md(m))
    print(f"  MANIFEST: v{a.version} ({a.commit[:7]}), 이전 {a.prev or '-'}, 마이그레이션 최신 {m['migrations']['latest']:04d} (신규 {len(new_migs)}), 되돌리기 {m['rollback']}")
    return 0


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f}GB" if n >= 1e8 else f"{n / 1e6:.0f}MB"


def _release_md(m: dict) -> str:
    rb = ("**앱만 되돌리기 가능**: 이 릴리스는 DB 구조를 바꾸지 않습니다. 문제가 생기면 이전 코드로 되돌리고 DB는 그대로 씁니다."
          if m["rollback"] == "app_only" else
          "**DB 복원이 필요한 릴리스**: DB 구조가 바뀝니다. 되돌릴 때는 업그레이드 직전 백업(DB + storage)을 함께 복원해야 하며, 업그레이드 이후 생긴 기록은 사라집니다.")
    lines = [
        f"# lawa v{m['version']} ({m['tag']})",
        "",
        f"- 커밋: `{m['commit_short']}` · 이전 릴리스: `{m['previous_tag'] or '-'}` · 빌드: {m['built_at']}",
        f"- 패키지 도구 커밋: `{m['packaging_tools_commit']}`",
        "",
        "## 변경 내역",
        *([f"- {c}" for c in m["changes"]] or ["- (없음)"]),
        "",
        "## DB 변경과 되돌리기",
        f"- 마이그레이션 최신 번호: {m['migrations']['latest']:04d} · 이번 릴리스에서 추가: {', '.join(m['migrations']['new_since_previous']) or '없음'}",
        f"- 모델·DB 코드 변경 파일: {', '.join(m['schema_changed_since_previous']) or '없음'}",
        f"- {rb}",
        "",
        "## 필요한 구성",
        f"- {m['runtime']['platform']}, Python {m['runtime']['python']} (uv), Node {m['runtime']['node']}, Ollama (빌드 시 서버 {m['runtime']['ollama_server_at_build']}), PostgreSQL {m['runtime']['postgresql_client']} 또는 SQLite, ffmpeg",
        *[f"- Ollama 모델 `{o['name']}` ({_gb(o['size'])})" for o in m["models"]["ollama"]],
        *[f"- STT 모델 `{s['name']}` ({_gb(s['size'])}, 파일 {s['files']}개)" for s in m["models"]["stt"]],
        "",
        "## 설치 순서",
        "1. 패키지 확인: `./verify.sh` (SHA256SUMS 전체 대조)",
        "2. 새 설치: `./install.sh --target <설치 폴더> --env <설정 파일> [--import-ollama]`",
        "3. 업그레이드: 앱을 멈춘 뒤 `./upgrade.sh --target <설치 폴더>` (DB·storage 백업 → 코드 교체 → DB 마이그레이션 → 확인)",
        "4. 시작: `<설치 폴더>/scripts/run-service.sh backend|worker|frontend` 또는 `scripts/launchd/install.sh`",
        "5. 되돌리기: `./rollback.sh --target <설치 폴더>` (위 ‘DB 변경과 되돌리기’ 참고)",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("wheels")
    w.add_argument("lock", type=Path)
    w.add_argument("src", type=Path)
    w.add_argument("dest", type=Path)
    mf = sub.add_parser("manifest")
    for k in ("pkg", "app", "repo", "tag", "commit", "version", "prev", "tools-commit", "build-backend-url", "build-cookie",
              "python", "node", "ollama", "pg", "ollama-models", "stt-models"):
        mf.add_argument(f"--{k}", default="")
    a = p.parse_args()
    if a.cmd == "wheels":
        return wheels(a.lock, a.src, a.dest)
    return manifest(a)


if __name__ == "__main__":
    raise SystemExit(main())
