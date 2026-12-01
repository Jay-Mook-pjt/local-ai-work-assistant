"""SI-M: concurrent-use measurement (user decision 2026-11-30: 10 simultaneous users).

Runs against an isolated stack (scripts/offline/run-offline-test.sh load_test), never the real database:
  1. seeds two SI projects through the API (admin) and 10 users with project roles (PM, PL, MEMBER×5, TESTER×2, + one
     member of both projects), 40 requirements · 60 WBS items · 20 defects · 8 documents per project
  2. stages 1 → 5 → 10 users with think time (0.5–1.5 s, like people clicking), then 10 users without think time (stress)
     — reads (dashboard, lists, WBS, traceability, quality, search, intelligence) and writes by role (progress, new
     requirement, defect, change request draft)
  3. cache race: 10 users open the same project's intelligence page at the same moment after its data changed
  4. local LLM queue: 10 users ask the AI a question at the same moment (Ollama answers one at a time)
Every response is recorded; a 5xx or a refused request a role should be allowed to make counts as an error.
"""

from __future__ import annotations

import io
import os
import random
import secrets
import statistics
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from tests.integration.e2e import API, Check, write_report

HDR = {"X-Requested-With": "lawa"}
STAGES = [(1, 30, True), (5, 45, True), (10, 60, True), (10, 45, False)]  # users, seconds, think time
if os.environ.get("LOAD_QUICK"):
    STAGES = [(1, 5, True), (5, 8, True), (10, 10, True), (10, 8, False)]
checks: list[Check] = []
WORDS = ["청약", "심사", "전자서명", "보험료", "계약", "조회", "배치", "인터페이스", "화면", "결제", "알림", "권한"]


def ok(area: str, name: str, cond: bool, detail: str = "") -> None:
    checks.append(Check(area, name, bool(cond), detail))
    print(f"  {'✅' if cond else '❌'} {area} · {name}: {detail}", flush=True)


def login(u: str, p: str) -> httpx.Client:
    c = httpx.Client(base_url=API, timeout=120, headers=HDR)
    c.post("/api/auth/login", json={"username": u, "password": p}).raise_for_status()
    return c


def must(r: httpx.Response, code: int = 200) -> dict:
    if r.status_code != code:
        raise AssertionError(f"{r.request.method} {r.request.url.path} → {r.status_code}: {r.text[:200]}")
    return r.json() if r.content else {}


# ---- seeding ---------------------------------------------------------------------------------------------------


def seed(admin: httpx.Client) -> dict:
    t0 = time.perf_counter()
    team = [("pm", "PM", "PM"), ("pl", "PL", "PL"), ("m1", "MEMBER", "MEMBER"), ("m2", "MEMBER", "MEMBER"), ("m3", "MEMBER", "MEMBER"),
            ("m4", "MEMBER", "MEMBER"), ("m5", "MEMBER", "MEMBER"), ("t1", "MEMBER", "TESTER"), ("t2", "MEMBER", "TESTER"), ("both", "MEMBER", "MEMBER")]
    users = {}
    for name, role, prole in team:
        pw = secrets.token_urlsafe(14)
        u = must(admin.post("/api/admin/users", json={"username": f"ld-{name}", "password": pw, "role": role, "display_name": name}), 201)
        users[name] = {"id": u["id"], "pw": pw, "prole": prole}
    projects = []
    for k, (pname, code) in enumerate((("차세대 청약 시스템", "NXT"), ("보험금 지급 고도화", "CLM"))):
        pid = must(admin.post("/api/projects", json={"name": pname, "project_code": code}), 201)["id"]
        for name, info in users.items():
            if name == "both" or (k == 0) == (name in ("pm", "pl", "m1", "m2", "m3", "t1")) or name in ("pm", "pl"):
                must(admin.post(f"/api/projects/{pid}/members", json={"user_id": info["id"], "project_role": info["prole"]}), 201)
        members = [n for n in users if n == "both" or n in ("pm", "pl") or (k == 0) == (n in ("m1", "m2", "m3", "t1"))]
        reqs = [must(admin.post(f"/api/projects/{pid}/requirements", json={"title": f"{random.choice(WORDS)} {random.choice(WORDS)} 기능 {i + 1}",
                                                                           "acceptance_criteria": "정상 처리된다"}), 201)["id"] for i in range(40)]
        devs = [n for n in members if users[n]["prole"] == "MEMBER"]
        wbs = []
        for i in range(60):
            w = must(admin.post(f"/api/projects/{pid}/wbs", json={"title": f"작업 {i + 1} {random.choice(WORDS)}", "planned_start": "2026-12-01",
                                                                   "planned_end": "2027-03-31", "assignee_user_id": users[devs[i % len(devs)]]["id"]}), 201)
            wbs.append((w["id"], devs[i % len(devs)]))
        for i in range(0, 40, 2):
            must(admin.post(f"/api/projects/{pid}/links", json={"source_type": "WBS", "source_id": wbs[i][0], "relation_type": "IMPLEMENTS",
                                                                 "target_type": "REQUIREMENT", "target_id": reqs[i]}), 201)
        for i in range(20):
            must(admin.post(f"/api/projects/{pid}/defects", json={"title": f"{random.choice(WORDS)} 오류 {i + 1}", "severity": random.choice(["MINOR", "MAJOR"])}), 201)
        for i in range(8):
            body = "\n".join(f"{j + 1}. {random.choice(WORDS)} {random.choice(WORDS)} 처리 기준은 {random.randint(1, 30)}일 이내로 한다." for j in range(40))
            must(admin.post(f"/api/projects/{pid}/documents", files={"file": (f"설계문서{i + 1}.txt", io.BytesIO(body.encode()), "text/plain")}), 201)
        projects.append({"id": pid, "members": members, "reqs": reqs, "wbs": wbs})
    return {"users": users, "projects": projects, "seconds": time.perf_counter() - t0}


# ---- one virtual user ---------------------------------------------------------------------------------------------


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.errors: list[str] = []
        self.count = 0

    def add(self, key: str, secs: float, status: int, detail: str = "") -> None:
        with self.lock:
            self.lat[key].append(secs)
            self.count += 1
            if status >= 500 or status in (401, 403, 404, 409, 422) and not key.startswith("x:"):
                self.errors.append(f"{key} → {status} {detail[:120]}")


def actions(name: str, prole: str, p: dict) -> list[tuple[int, str, callable]]:
    pid = p["id"]
    mine = [w for w, who in p["wbs"] if who == name]
    reads = [
        (6, "GET /api/dashboard", lambda c: c.get("/api/dashboard")),
        (5, "GET /api/projects", lambda c: c.get("/api/projects")),
        (5, "GET /projects/{id}", lambda c: c.get(f"/api/projects/{pid}")),
        (6, "GET /projects/{id}/requirements", lambda c: c.get(f"/api/projects/{pid}/requirements")),
        (6, "GET /projects/{id}/wbs", lambda c: c.get(f"/api/projects/{pid}/wbs")),
        (3, "GET /projects/{id}/trace/matrix", lambda c: c.get(f"/api/projects/{pid}/trace/matrix")),
        (3, "GET /projects/{id}/quality", lambda c: c.get(f"/api/projects/{pid}/quality")),
        (4, "GET /projects/{id}/defects", lambda c: c.get(f"/api/projects/{pid}/defects")),
        (4, "POST /api/search", lambda c: c.post("/api/search", json={"project_id": pid, "query": f"{random.choice(WORDS)} 처리 기준"})),
        (3, "GET /api/tasks", lambda c: c.get("/api/tasks")),
        (2, "GET /api/approvals", lambda c: c.get("/api/approvals")),
        (2, "GET /projects/{id}/intelligence", lambda c: c.get(f"/api/projects/{pid}/intelligence")),
    ]
    writes = []
    if prole == "MEMBER" and mine:
        writes.append((4, "PATCH /wbs/{id} (진척)", lambda c: c.patch(f"/api/wbs/{random.choice(mine)}", json={"progress": random.randint(0, 100)})))
    if prole in ("PL", "PM"):
        writes.append((3, "POST /projects/{id}/requirements", lambda c: c.post(f"/api/projects/{pid}/requirements", json={"title": f"추가 요구 {secrets.token_hex(3)}"})))
    if prole == "TESTER":
        writes.append((4, "POST /projects/{id}/defects", lambda c: c.post(f"/api/projects/{pid}/defects", json={"title": f"부하 중 발견 {secrets.token_hex(3)}"})))
    if prole == "PM":
        writes.append((2, "POST /projects/{id}/change-requests", lambda c: c.post(f"/api/projects/{pid}/change-requests", json={"title": f"변경 {secrets.token_hex(3)}"})))
    return reads + writes


def vuser(c: httpx.Client, acts, stats: Stats, until: float, think: bool) -> None:
    weights = [a[0] for a in acts]
    while time.monotonic() < until:
        _, key, fn = random.choices(acts, weights=weights)[0]
        t = time.perf_counter()
        try:
            r = fn(c)
            stats.add(key, time.perf_counter() - t, r.status_code, r.text if r.status_code >= 400 else "")
        except httpx.HTTPError as exc:
            stats.add(key, time.perf_counter() - t, 599, repr(exc))
        if think:
            time.sleep(random.uniform(0.5, 1.5))


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else 0.0


def run_stage(clients: list, plans: list, users: int, secs: int, think: bool) -> tuple[Stats, float]:
    stats = Stats()
    until = time.monotonic() + secs
    t0 = time.perf_counter()
    with ThreadPoolExecutor(users) as pool:
        for i in range(users):
            pool.submit(vuser, clients[i], plans[i], stats, until, think)
    return stats, time.perf_counter() - t0


def main() -> int:  # noqa: PLR0915
    random.seed(20261130)
    admin = login(os.environ["E2E_USER"], os.environ["E2E_PASSWORD"])
    print("[load] seeding", flush=True)
    s = seed(admin)
    ok("준비", "데이터 생성 (프로젝트 2 · 요구사항 80 · WBS 120 · 결함 40 · 문서 16 · 사용자 10)", True, f"{s['seconds']:.0f}초")
    names = list(s["users"])
    clients, plans = [], []
    for n in names:
        info = s["users"][n]
        p = next(pr for pr in s["projects"] if n in pr["members"])
        clients.append(login(f"ld-{n}", info["pw"]))
        plans.append(actions(n, info["prole"], p))
    time.sleep(15)  # let the document index / embedding jobs of the seed finish

    rows = ["| 단계 | 동시 사용자 | 생각 시간 | 요청 수 | 처리량 (요청/초) | p50 ms | p95 ms | 최대 ms | 오류 |", "|---|---|---|---|---|---|---|---|---|"]
    per_ep: dict[str, list[float]] = defaultdict(list)
    stage_results = []
    for users, secs, think in STAGES:
        print(f"[load] stage {users} users · {secs}s · think={think}", flush=True)
        st, wall = run_stage(clients, plans, users, secs, think)
        allv = [v for vs in st.lat.values() for v in vs]
        rows.append(f"| {len(stage_results) + 1} | {users} | {'0.5~1.5초' if think else '없음 (스트레스)'} | {st.count} | {st.count / wall:.1f} | "
                    f"{pct(allv, .5) * 1000:.0f} | {pct(allv, .95) * 1000:.0f} | {max(allv) * 1000:.0f} | {len(st.errors)} |")
        if users == 10 and think:
            for k, v in st.lat.items():
                per_ep[k] = v
        stage_results.append((users, think, st, allv))
        for e in st.errors[:5]:
            print("     error:", e)
    print("\n".join(rows))
    ten = next(x for x in stage_results if x[0] == 10 and x[1])
    stress = next(x for x in stage_results if x[0] == 10 and not x[1])
    total_err = sum(len(x[2].errors) for x in stage_results)
    ok("부하", "10명 동시 사용 (생각 시간 포함) p95 < 1초", pct(ten[3], .95) < 1.0, f"p95 {pct(ten[3], .95) * 1000:.0f}ms · 최대 {max(ten[3]) * 1000:.0f}ms")
    ok("부하", "10명 스트레스 (생각 시간 없음) p95 < 3초", pct(stress[3], .95) < 3.0, f"p95 {pct(stress[3], .95) * 1000:.0f}ms · 최대 {max(stress[3]) * 1000:.0f}ms")
    ok("부하", "전 단계 오류 0건 (5xx·허용된 요청의 거부)", total_err == 0, f"{total_err}건" + (": " + "; ".join(e for x in stage_results for e in x[2].errors[:3]) if total_err else ""))
    ep_rows = ["| 요청 | 횟수 | p50 ms | p95 ms | 최대 ms |", "|---|---|---|---|---|"]
    for k, v in sorted(per_ep.items(), key=lambda kv: -pct(kv[1], .95)):
        ep_rows.append(f"| {k} | {len(v)} | {pct(v, .5) * 1000:.0f} | {pct(v, .95) * 1000:.0f} | {max(v) * 1000:.0f} |")

    # ---- cache race: the same intelligence page, opened by 10 people at once after a change -------------------------
    p0 = s["projects"][0]
    race = []
    for rnd in range(3):
        must(admin.post(f"/api/projects/{p0['id']}/defects", json={"title": f"캐시 무효화 {rnd}"}), 201)  # changes the fingerprint
        who = [clients[i] for i, n in enumerate(names) if n in p0["members"]]
        who = (who * 4)[:10]
        bar = threading.Barrier(len(who))

        def hit(c):
            bar.wait()
            return c.get(f"/api/projects/{p0['id']}/intelligence").status_code

        with ThreadPoolExecutor(len(who)) as pool:
            race += list(pool.map(hit, who))
    bad = [x for x in race if x != 200]
    ok("동시성", "같은 프로젝트 인텔리전스 10명 동시 조회 ×3 (캐시 갱신 경합)", not bad, f"{len(race)}회 중 실패 {len(bad)}건 {sorted(set(bad))}")

    # ---- local LLM queue -------------------------------------------------------------------------------------------
    t_q = time.perf_counter()

    def ask(i: int):
        c = clients[i]
        n = names[i]
        pid = next(pr for pr in s["projects"] if n in pr["members"])["id"]
        t = time.perf_counter()
        sess = must(c.post("/api/chat/sessions", json={"project_id": pid}), 201)
        must(c.post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": f"설계문서에서 {WORDS[i]} 처리 기준은 며칠 이내야?"}), 202)
        while True:
            m = must(c.get(f"/api/chat/sessions/{sess['id']}"))["messages"][-1]
            if m["status"] not in ("PENDING", "RUNNING") or time.perf_counter() - t > 900:
                return m["status"], time.perf_counter() - t, m.get("mode")
            time.sleep(1)

    with ThreadPoolExecutor(10) as pool:
        llm = list(pool.map(ask, range(10)))
    done = [x for x in llm if x[0] == "DONE"]
    waits = sorted(x[1] for x in llm)
    modes = {m: sum(1 for x in llm if x[2] == m) for m in sorted({str(x[2]) for x in llm})}
    ok("AI 대기열", "10명 동시 AI 질의 — 모두 답변", len(done) == 10, f"DONE {len(done)}/10 · 방식 {modes} (AI = 로컬 LLM 답변, RECORDS = 찾은 기록만)")
    ok("AI 대기열", "답변까지 걸린 시간 (첫 답 · 중앙값 · 마지막) — 마지막 < 10분", waits[-1] < 600,
       f"{waits[0]:.0f}초 · {statistics.median(waits):.0f}초 · {waits[-1]:.0f}초 (전체 {time.perf_counter() - t_q:.0f}초)")
    # reads keep working while the LLM is busy
    lat = []
    with ThreadPoolExecutor(10) as pool:
        busy = pool.submit(lambda: list(ThreadPoolExecutor(10).map(ask, range(10))))
        time.sleep(3)
        for _ in range(30):
            t = time.perf_counter()
            r = clients[2].get(f"/api/projects/{s['projects'][0]['id']}/wbs")
            lat.append((time.perf_counter() - t, r.status_code))
            time.sleep(0.3)
        busy.result()
    ok("AI 대기열", "AI가 답변하는 동안 화면 조회 지연 없음 (WBS p95 < 1초)", pct([x[0] for x in lat], .95) < 1.0 and all(x[1] == 200 for x in lat),
       f"p95 {pct([x[0] for x in lat], .95) * 1000:.0f}ms")

    for c in (*clients, admin):
        c.close()
    path = write_report("Load test", [
        "## 동시 접속 부하 측정 (사용자 결정 2026-11-30: 동시 10명)",
        f"대상: 격리 스택 {API} · DB {os.environ.get('DATABASE_URL', '?').split(':')[0]} · Mac mini M5 Pro 24GB · 단계 {STAGES}",
        "| 영역 | 항목 | 결과 | 상세 |\n|---|---|---|---|\n" + "\n".join(f"| {k.area} | {k.name} | {'✅' if k.ok else '❌'} | {k.detail.replace('|', '/')} |" for k in checks),
        "## 단계별\n" + "\n".join(rows), "## 요청별 (10명 · 생각 시간 포함 단계)\n" + "\n".join(ep_rows)])
    print(f"[load] {sum(k.ok for k in checks)}/{len(checks)} passed · report: {path}")
    return 0 if all(k.ok for k in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
