"""Ops/dev separation PHASE 2: drives a TEST installation of a release package (used by rc-test.sh only).

    rc_drive.py e2e      --base URL --root DIR --audio WAV --secret FILE --state OUT.json   first account (setup code) or
                         login, project, meeting upload + analysis, tasks, DOCX, chat — through the Next.js server
    rc_drive.py verify   --base URL --state STATE.json [--secret FILE]                      after an upgrade: the old
                         session still works, the same records and files come back, a new chat answer works
    rc_drive.py snapshot --env ENVFILE --root DIR --out OUT.json                           row count of every table +
                         sha256 of every storage file
    rc_drive.py compare  BEFORE.json AFTER.json                                             nothing lost

The account password is generated here and written only to --secret (mode 600); it is never printed.
Refuses any address on the production ports (3000/8000) and any database on 5432 or named `lawa`.
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlparse

H = {"X-Requested-With": "lawa"}
GROWS_ONLY = {"audit_logs", "sessions", "llm_calls", "background_jobs", "schema_version"}  # may grow during the test


def _safe_base(base: str) -> str:
    u = urlparse(base)
    if u.hostname not in ("127.0.0.1", "localhost") or u.port in (3000, 8000, None):
        sys.exit(f"운영 주소로 보이는 대상은 거부합니다: {base}")
    return base.rstrip("/")


class Client:
    def __init__(self, base: str, jar_file: Path):
        self.base = _safe_base(base)
        self.jar = http.cookiejar.MozillaCookieJar(str(jar_file))
        if jar_file.exists():
            self.jar.load(ignore_discard=True, ignore_expires=True)
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def save(self) -> None:
        self.jar.save(ignore_discard=True, ignore_expires=True)

    def raw(self, method: str, path: str, data: bytes | None = None, ctype: str = "application/json", timeout: int = 120):
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={**H, **({"Content-Type": ctype} if data else {})})
        return self.op.open(req, timeout=timeout)

    def call(self, method: str, path: str, body=None, raw: bytes | None = None, ctype: str = "application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        with self.raw(method, path, data, ctype) as r:
            return json.loads(r.read() or "null")


def _wait(fn, done, every=3.0, limit=1800):
    t0 = time.time()
    while True:
        v = fn()
        if done(v):
            return v, time.time() - t0
        if time.time() - t0 > limit:
            raise TimeoutError("시간 초과")
        time.sleep(every)


def _items(c: Client, meeting_id: str) -> int:
    return sum(1 for i in c.call("GET", "/api/action-items") if i.get("meeting_id") == meeting_id)


def e2e(a) -> int:
    root, state_file, secret = Path(a.root), Path(a.state), Path(a.secret)
    c = Client(a.base, state_file.with_suffix(".cookies"))
    out: dict = {"base": c.base}
    st = c.call("GET", "/api/auth/status")
    if not st["has_users"]:
        code = (root / "logs/setup-code.txt").read_text().strip()
        user, pw = "rcadmin", "rc-" + secrets.token_urlsafe(14)
        secret.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"{user}\n{pw}\n")
        c.call("POST", "/api/auth/setup", {"username": user, "password": pw, "setup_code": code})
        out["first_account"] = "setup code"
    else:
        user, pw = secret.read_text().split()
        c.call("POST", "/api/auth/login", {"username": user, "password": pw})
        out["first_account"] = "existing (login)"
    out["cookies"] = sorted({ck.name for ck in c.jar})
    p = c.call("POST", "/api/projects", {"name": f"릴리스 시험 {a.label}(가상)", "project_code": f"RC{uuid.uuid4().hex[:4].upper()}"})
    m = c.call("POST", "/api/meetings", {"title": f"릴리스 시험 회의 {a.label}(합성)", "meeting_date": "2026-12-05", "project_id": p["id"]})
    wav = Path(a.audio).read_bytes()
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="synth-meeting.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode() + wav + f"\r\n--{b}--\r\n".encode()
    c.call("POST", f"/api/meetings/{m['id']}/audio", raw=body, ctype=f"multipart/form-data; boundary={b}")
    job = c.call("POST", f"/api/meetings/{m['id']}/analyze")
    j, secs = _wait(lambda: c.call("GET", f"/api/jobs/{job['id']}"), lambda j: j["status"] in ("COMPLETED", "FAILED", "CANCELLED"))
    out["analysis"] = {"status": j["status"], "seconds": round(secs), "error": (j.get("error_message") or "")[:200]}
    out["action_items"] = _items(c, m["id"])
    doc = c.call("POST", f"/api/meetings/{m['id']}/export")
    with c.raw("GET", f"/api/documents/{doc['id']}/download") as r:
        out["docx_sha256"] = hashlib.sha256(r.read()).hexdigest()
    s = c.call("POST", "/api/chat/sessions", {"project_id": p["id"]})
    c.call("POST", f"/api/chat/sessions/{s['id']}/messages", {"content": "이번 회의에서 정한 할 일 알려줘"})
    msgs, secs = _wait(lambda: c.call("GET", f"/api/chat/sessions/{s['id']}")["messages"], lambda ms: ms[-1]["status"] != "PENDING", every=2, limit=600)
    out["chat"] = {"status": msgs[-1]["status"], "sources": len(msgs[-1].get("sources") or []), "seconds": round(secs), "chars": len(msgs[-1]["content"] or "")}
    out.update(project_id=p["id"], meeting_id=m["id"], document_id=doc["id"], chat_session_id=s["id"], chat_messages=len(msgs))
    c.save()
    state_file.write_text(json.dumps(out, ensure_ascii=False, indent=2))
    print(json.dumps(out, ensure_ascii=False))
    ok = out["analysis"]["status"] == "COMPLETED" and out["action_items"] > 0 and out["chat"]["status"] not in ("FAILED", "PENDING")
    return 0 if ok else 1


def verify(a) -> int:
    state_file = Path(a.state)
    st = json.loads(state_file.read_text())
    c = Client(a.base, state_file.with_suffix(".cookies"))
    out: dict = {}
    me = c.call("GET", "/api/auth/status")
    out["old_session_still_valid"] = bool(me["authenticated"])
    if not me["authenticated"] and a.secret:
        user, pw = Path(a.secret).read_text().split()
        c.call("POST", "/api/auth/login", {"username": user, "password": pw})
    m = c.call("GET", f"/api/meetings/{st['meeting_id']}")
    out["meeting_status"] = m.get("status")
    out["action_items"] = {"before": st["action_items"], "after": _items(c, st["meeting_id"])}
    with c.raw("GET", f"/api/documents/{st['document_id']}/download") as r:
        out["docx_same"] = hashlib.sha256(r.read()).hexdigest() == st["docx_sha256"]
    msgs = c.call("GET", f"/api/chat/sessions/{st['chat_session_id']}")["messages"]
    out["chat_messages"] = {"before": st["chat_messages"], "after": len(msgs)}
    c.call("POST", f"/api/chat/sessions/{st['chat_session_id']}/messages", {"content": "업그레이드 후 확인: 이 회의의 할 일 담당자는?"})
    msgs, secs = _wait(lambda: c.call("GET", f"/api/chat/sessions/{st['chat_session_id']}")["messages"], lambda ms: ms[-1]["status"] != "PENDING", every=2, limit=600)
    out["new_chat_after_upgrade"] = {"status": msgs[-1]["status"], "sources": len(msgs[-1].get("sources") or []), "seconds": round(secs)}
    c.save()
    print(json.dumps(out, ensure_ascii=False))
    ok = (out["action_items"]["before"] == out["action_items"]["after"] and out["docx_same"]
          and out["chat_messages"]["before"] == out["chat_messages"]["after"] and out["new_chat_after_upgrade"]["status"] not in ("FAILED", "PENDING"))
    return 0 if ok else 1


def snapshot(a) -> int:
    from sqlalchemy import create_engine, inspect, text  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    env = {}
    for line in Path(a.env).read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    url = make_url(env["DATABASE_URL"])
    if url.get_backend_name() != "sqlite" and ((url.port or 5432) == 5432 or url.database == "lawa"):
        sys.exit("운영 DB로 보이는 대상은 거부합니다")
    eng = create_engine(url)
    counts = {}
    with eng.connect() as conn:
        for t in sorted(inspect(conn).get_table_names()):
            counts[t] = conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar()  # noqa: S608 - names from the inspector
    eng.dispose()
    storage = Path(a.root) / env.get("STORAGE_DIR", "storage")
    files = {str(p.relative_to(storage)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(storage.rglob("*")) if p.is_file()}
    Path(a.out).write_text(json.dumps({"tables": counts, "storage": files}, ensure_ascii=False, indent=2))
    print(f"테이블 {len(counts)}개 · 행 {sum(counts.values())} · storage 파일 {len(files)}개")
    return 0


def compare(a) -> int:
    b, f = json.loads(Path(a.before).read_text()), json.loads(Path(a.after).read_text())
    problems = []
    for t, n in b["tables"].items():
        m = f["tables"].get(t)
        if m is None:
            problems.append(f"테이블 없어짐: {t}")
        elif m < n or (m != n and t not in GROWS_ONLY):
            problems.append(f"{t}: {n} → {m}")
    new_tables = sorted(set(f["tables"]) - set(b["tables"]))
    lost = [p for p in b["storage"] if p not in f["storage"]]
    changed = [p for p in b["storage"] if p in f["storage"] and f["storage"][p] != b["storage"][p]]
    grew = {t: f"{b['tables'][t]}→{f['tables'][t]}" for t in b["tables"] if t in f["tables"] and f["tables"][t] != b["tables"][t]}
    print(json.dumps({"tables_before": len(b["tables"]), "tables_after": len(f["tables"]), "new_tables": new_tables,
                      "rows_before": sum(b["tables"].values()), "changed_counts": grew,
                      "storage_files": [len(b["storage"]), len(f["storage"])], "storage_lost": lost, "storage_changed": changed,
                      "problems": problems}, ensure_ascii=False))
    return 1 if (problems or lost or changed) else 0


def health(_a) -> int:
    h = json.load(sys.stdin)
    comps = h.get("components", {})
    flags = " ".join(f"{k}={'정상' if v.get('ok') else '오류'}" for k, v in comps.items())
    print(f"health: {h.get('status')} · version {h.get('version')} · commit {h.get('commit')} · {flags} · 화자 분리: {comps.get('diarization', {}).get('detail')}")
    return 0


# ---- PHASE 3: key screens and stored files of a (restored) installation ---------------------------------------

PAGES_FIXED = ["/", "/projects", "/meetings", "/tasks", "/assistant", "/reports", "/documents", "/history", "/me", "/admin"]


def _summ(v):
    """A comparable summary of an API answer: list → count + ids, dict → size of its lists."""
    if isinstance(v, list):
        ids = sorted(str(x["id"]) for x in v if isinstance(x, dict) and "id" in x)
        return {"n": len(v), "ids": ids} if ids else {"n": len(v)}
    if isinstance(v, dict):
        return {k: len(x) for k, x in sorted(v.items()) if isinstance(x, list)} or {"keys": len(v)}
    return {"value": v is not None}


def screens(a) -> int:
    state = Path(a.out).with_suffix(".cookies")
    c = Client(a.base, state)
    user, pw = Path(a.secret).read_text().split()
    c.call("POST", "/api/auth/login", {"username": user, "password": pw})
    res: dict = {}
    bad: list[str] = []

    def get(path, key=None, status_only=False):
        try:
            v = c.call("GET", path)
            res[key or path] = "ok" if status_only else _summ(v)
            return v
        except urllib.error.HTTPError as exc:
            res[key or path] = f"HTTP {exc.code}"
            bad.append(f"{path} → HTTP {exc.code}")
            return None

    get("/api/dashboard")
    get("/api/admin/users")
    get("/api/admin/backups", status_only=True)
    projects = get("/api/projects") or []
    for p in projects:
        for sub in ("", "/meetings", "/action-items", "/decisions", "/issues", "/memory"):
            get(f"/api/projects/{p['id']}{sub}")
    meetings = get("/api/meetings") or []
    for m in meetings:
        for sub in ("", "/transcript", "/minutes", "/documents"):
            get(f"/api/meetings/{m['id']}{sub}")
    get("/api/action-items")
    for s in get("/api/chat/sessions") or []:
        d = get(f"/api/chat/sessions/{s['id']}", status_only=True)
        res[f"/api/chat/sessions/{s['id']}#messages"] = len((d or {}).get("messages") or [])
    get("/api/reports")
    pages = PAGES_FIXED + [f"/projects/{p['id']}" for p in projects] + [f"/meetings/{m['id']}" for m in meetings]
    for page in pages:
        try:
            with c.raw("GET", page) as r:
                final = urlparse(r.geturl()).path
                ok = r.status == 200 and not final.startswith("/login")
                res[f"page {page}"] = "ok" if ok else f"{r.status} → {final}"
                if not ok:
                    bad.append(f"화면 {page} → {final}")
        except urllib.error.HTTPError as exc:
            res[f"page {page}"] = f"HTTP {exc.code}"
            bad.append(f"화면 {page} → HTTP {exc.code}")
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1, sort_keys=True))
    print(f"핵심 화면·API {len(res)}개 확인 · 프로젝트 {len(projects)} · 회의 {len(meetings)} · 문제 {len(bad)}" + ("" if not bad else ": " + "; ".join(bad[:8])))
    return 1 if bad else 0


def files(a) -> int:
    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.engine import make_url  # noqa: PLC0415

    env = dict(line.split("=", 1) for line in Path(a.env).read_text().splitlines() if "=" in line and not line.lstrip().startswith("#"))
    url = make_url(env["DATABASE_URL"].strip())
    if url.get_backend_name() != "sqlite" and ((url.port or 5432) == 5432 or url.database == "lawa"):
        sys.exit("운영 DB로 보이는 대상은 거부합니다")
    storage = Path(a.root) / env.get("STORAGE_DIR", "storage").strip()
    refs = [("audio_files", "stored_path"), ("audio_files", "processed_path"), ("documents", "stored_path"), ("knowledge_documents", "stored_path")]
    eng = create_engine(url)
    out, missing = {}, []
    with eng.connect() as conn:
        for t, col in refs:
            for (rel,) in conn.execute(text(f'SELECT "{col}" FROM "{t}" WHERE "{col}" IS NOT NULL')):  # noqa: S608 - fixed names
                f = (storage / rel).resolve()
                if f.is_file() and f.is_relative_to(storage.resolve()):
                    out[f"{t}.{col}:{rel}"] = hashlib.sha256(f.read_bytes()).hexdigest()
                else:
                    missing.append(f"{t}.{col}:{rel}")
    eng.dispose()
    Path(a.out).write_text(json.dumps({"files": out, "missing": missing}, ensure_ascii=False, indent=1))
    print(f"DB가 가리키는 파일 {len(out) + len(missing)}개 · 열림 {len(out)} · 없음 {len(missing)}" + (": " + ", ".join(missing[:5]) if missing else ""))
    return 1 if missing else 0


def same(a) -> int:
    """Two screens/files results are identical (except entries named in --ignore-prefix)."""
    x, y = json.loads(Path(a.first).read_text()), json.loads(Path(a.second).read_text())
    if "files" in x:
        x, y = x["files"], y["files"]
    keys = sorted(set(x) | set(y))
    diff = [k for k in keys if x.get(k) != y.get(k) and not any(k.startswith(p) for p in (a.ignore or []))]
    print(f"비교 {len(keys)}개 항목 · 다름 {len(diff)}" + ("" if not diff else ": " + "; ".join(f"{k}: {x.get(k)} → {y.get(k)}" for k in diff[:6])))
    return 1 if diff else 0


def main() -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("e2e")
    for k in ("base", "root", "audio", "secret", "state"):
        e.add_argument(f"--{k}", required=True)
    e.add_argument("--label", default="")
    v = sub.add_parser("verify")
    v.add_argument("--base", required=True)
    v.add_argument("--state", required=True)
    v.add_argument("--secret", default="")
    s = sub.add_parser("snapshot")
    for k in ("env", "root", "out"):
        s.add_argument(f"--{k}", required=True)
    sub.add_parser("health")
    sc = sub.add_parser("screens")
    for k in ("base", "secret", "out"):
        sc.add_argument(f"--{k}", required=True)
    fi = sub.add_parser("files")
    for k in ("env", "root", "out"):
        fi.add_argument(f"--{k}", required=True)
    sm = sub.add_parser("same")
    sm.add_argument("first")
    sm.add_argument("second")
    sm.add_argument("--ignore", action="append")
    c = sub.add_parser("compare")
    c.add_argument("before")
    c.add_argument("after")
    a = p.parse_args()
    try:
        return {"e2e": e2e, "verify": verify, "health": health, "screens": screens, "files": files, "same": same, "snapshot": snapshot, "compare": compare}[a.cmd](a)
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code} {exc.url}: {exc.read()[:300].decode(errors='replace')}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
