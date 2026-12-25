"""시연용 데이터 생성 (개발 인스턴스 전용, http://127.0.0.1:8001).

실제 API를 사람이 쓰는 순서대로 호출해 시연 데이터를 만듭니다. 운영(:8000)에는 절대 쓰지 않습니다.
  - 계정 4개(김민수 PM · 박정우 PL · 이지은 개발자 · 최윤아 테스트 담당) → database/secrets/demo-accounts.txt
  - 프로젝트 2개: 방카슈랑스 테스트 자동화(BANCA, 주 시연), 변액보험 상품 검증(VUL, 분리 확인용)
  - 회의 3건(합성 음성 → 실제 STT·화자 분리·LLM 처리): BANCA 1차(메모리 승인), VUL 1건, BANCA 2차(메모리 미승인 — 시연에서 승인)
  - 요구사항 6 · WBS 13(기준 일정, 지연 포함) · 추적성 연결 · 산출물 3 · 업무 문서 1 · 테스트 3 · 결함 1 · 변경 요청 1(영향 확정, 승인 전)
  - 주간 업무보고 1건(로컬 LLM 초안 → 확정), 기술 환경, 용어집
  - 라이브 업로드용 음성: ~/Desktop/시연_회의.m4a (업로드하지 않음)

실행 (lawa-dev/backend 에서): .venv/bin/python ../scripts/demo/seed_demo.py
"""

from __future__ import annotations

import dataclasses
import io
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("E2E_API", "http://127.0.0.1:8001")

from tests.integration.e2e import synthesize  # noqa: E402
from tests.integration.project_scenarios import DECOY, FIRST, SECOND  # noqa: E402
from tests.integration.scenarios import SHORT  # noqa: E402

API = "http://127.0.0.1:8001"
HDR = {"X-Requested-With": "lawa"}
SECRETS = ROOT / "database" / "secrets"
DESKTOP_AUDIO = Path.home() / "Desktop" / "시연_회의.m4a"


def log(msg: str) -> None:
    print(f"[demo] {msg}", flush=True)


def login(user: str, pw: str) -> httpx.Client:
    c = httpx.Client(base_url=API, timeout=900, headers=HDR)
    c.post("/api/auth/login", json={"username": user, "password": pw}).raise_for_status()
    return c


def must(r: httpx.Response, code: int = 200):
    if r.status_code != code:
        raise SystemExit(f"❌ {r.request.method} {r.request.url.path} → {r.status_code} (기대 {code}): {r.text[:400]}")
    return r.json() if r.content else {}


def wait(fn, cond, timeout: float = 1200, every: float = 3.0):
    end = time.monotonic() + timeout
    while True:
        v = fn()
        if cond(v) or time.monotonic() > end:
            return v
        time.sleep(every)


# macOS 합성 음성이 잘못 읽어 음성 인식이 틀리게 적는 단어를 대본에서만 바꿉니다(시연 화면에 오인식이 나오지 않게).
TTS_FIX = {"사사오입으로": "반올림으로", "RPA 수행봇 스케줄 조정": "RPA 봇 실행 일정 조정", "결과 보고서 템플릿 작성은": "테스트 결과 보고서 양식 작성은"}


def tts_friendly(sc):
    def fix(t: str) -> str:
        for a, b in TTS_FIX.items():
            t = t.replace(a, b)
        return t
    return dataclasses.replace(sc, lines=[(ln[0], fix(ln[1]), *ln[2:]) for ln in sc.lines])


def run_meeting(c: httpx.Client, sc, project_id: str, audio: Path) -> str:
    body = {k: getattr(sc, k) for k in ("title", "meeting_date", "attendees", "purpose", "agenda", "instructions")} | {"project_id": project_id}
    m = c.post("/api/meetings", json=body).raise_for_status().json()
    with audio.open("rb") as f:
        c.post(f"/api/meetings/{m['id']}/audio", files={"file": (audio.name, f, "audio/mp4")}, timeout=600).raise_for_status()
    job = c.post(f"/api/meetings/{m['id']}/analyze", json={}).raise_for_status().json()
    t0 = time.time()
    j = wait(lambda: c.get(f"/api/jobs/{job['id']}").json(), lambda x: x["status"] in ("COMPLETED", "FAILED"))
    log(f"  {sc.title}: {j['status']} ({time.time() - t0:.0f}초) {j.get('error') or ''}")
    if j["status"] != "COMPLETED":
        raise SystemExit("회의 처리 실패")
    text = " ".join(s["text"] for s in c.get(f"/api/meetings/{m['id']}/transcript").json()["segments"])
    bad = [w for w in ("4452", "사사", "수행법", "결과, 보고서") if w in text]
    if bad:
        log(f"  ⚠️ 음성 인식 오류 남음: {bad}")
    return m["id"]


def approve_memory(c: httpx.Client, meeting_id: str) -> int:
    props = [p for p in c.get(f"/api/meetings/{meeting_id}/memory-proposals").json()["proposals"] if p["kind"] in ("DECISION", "ISSUE", "SUMMARY")]
    if props:
        c.post(f"/api/meetings/{meeting_id}/memory-proposals", json={"items": [{"key": p["key"], "action": "accept"} for p in props]}).raise_for_status()
    return len(props)


def main() -> None:  # noqa: PLR0915 — one story, top to bottom
    user, pw = (SECRETS / "dev-admin.txt").read_text().split()[:2]
    admin = login(user, pw)
    if any(p.get("project_code") == "BANCA" for p in must(admin.get("/api/projects"))):
        raise SystemExit("이미 BANCA 프로젝트가 있습니다. 백업으로 되돌린 뒤 다시 실행하세요.")

    # ---- 계정 · 조직 · 용어집 ------------------------------------------------------------------------------
    org = must(admin.post("/api/admin/organizations", json={"name": "디지털품질팀"}), 201)
    people = {"pm": ("김민수", "PM"), "pl": ("박정우", "PL"), "dev": ("이지은", "MEMBER"), "qa": ("최윤아", "MEMBER")}
    pw_of, uid = {}, {}
    for key, (name, role) in people.items():
        pw_of[key] = secrets.token_urlsafe(12)
        u = must(admin.post("/api/admin/users", json={"username": f"demo-{key}", "password": pw_of[key], "role": role,
                                                       "display_name": name, "organization_id": org["id"]}), 201)
        uid[key] = u["id"]
    lines = ["# 시연 계정 (개발 인스턴스 http://127.0.0.1:3001 전용)", *[f"demo-{k}\t{pw_of[k]}\t{people[k][0]}" for k in people]]
    (SECRETS / "demo-accounts.txt").write_text("\n".join(lines) + "\n")
    os.chmod(SECRETS / "demo-accounts.txt", 0o600)
    log("계정 4개 생성 → database/secrets/demo-accounts.txt")
    c = {k: login(f"demo-{k}", pw_of[k]) for k in people}
    for term, desc, aliases in (("CheckMATE", "보험 상품 계산 검증 도구", ["체크메이트"]),
                                ("방카슈랑스", "은행 창구에서 판매하는 보험 상품", ["방카"]),
                                ("상품설명서", "고객에게 교부하는 보험 상품 설명 문서", []),
                                ("RPA 봇", "테스트를 자동 실행하는 RPA 프로그램", [])):
        r = admin.post("/api/glossary", json={"term": term, "description": desc, "aliases": aliases})
        if r.status_code not in (200, 201, 409):
            must(r, 201)

    # ---- 프로젝트 · 단계 · 구성원 · 기술 환경 ---------------------------------------------------------------
    pm = c["pm"]
    a = must(pm.post("/api/projects", json={"name": "방카슈랑스 테스트 자동화", "project_code": "BANCA", "customer_name": "한빛생명",
                                             "manager": "김민수 과장", "start_date": "2026-11-02", "end_date": "2027-02-26", "status": "IN_PROGRESS",
                                             "keywords": ["CheckMATE", "체크메이트", "상품설명서", "약관"],
                                             "goal": "방카슈랑스 상품 테스트(상품설명서·CheckMATE·약관 대조) 자동화",
                                             "description": "방카슈랑스 판매 상품의 상품설명서 검증, CheckMATE 계산 검증, 약관 대조를 자동화한다."}), 201)
    b = must(pm.post("/api/projects", json={"name": "변액보험 상품 검증", "project_code": "VUL", "customer_name": "한빛생명",
                                             "manager": "김민수 과장", "start_date": "2026-11-16", "end_date": "2027-01-29", "status": "IN_PROGRESS",
                                             "goal": "변액보험 신상품 검증"}), 201)
    pa, pb = a["id"], b["id"]
    phases = must(pm.post(f"/api/projects/{pa}/phases/template"), 201)["phases"]
    plan = {"착수": ("DONE", "2026-11-02", "2026-11-06"), "분석": ("DONE", "2026-11-09", "2026-11-20"), "설계": ("IN_PROGRESS", "2026-11-23", "2026-12-11"),
            "개발": ("IN_PROGRESS", "2026-12-07", "2027-01-22"), "테스트": ("PLANNED", "2027-01-25", "2027-02-24"),
            "이행": ("PLANNED", "2027-02-22", "2027-02-26"), "종료": ("PLANNED", "2027-02-26", "2027-02-26")}
    ph_id = {}
    for ph in phases:
        st, s, e = plan[ph["name"]]
        body = {"status": st, "planned_start": s, "planned_end": e}
        if st != "PLANNED":
            body["actual_start"] = s
        if st == "DONE":
            body["actual_end"] = e
        must(pm.patch(f"/api/projects/{pa}/phases/{ph['id']}", json=body))
        ph_id[ph["name"]] = ph["id"]
    for key, role in (("pl", "PL"), ("dev", "DEVELOPER"), ("qa", "TESTER")):
        must(pm.post(f"/api/projects/{pa}/members", json={"user_id": uid[key], "project_role": role}), 201)
    must(pm.post(f"/api/projects/{pb}/members", json={"user_id": uid["pl"], "project_role": "PL"}), 201)
    must(pm.put(f"/api/projects/{pa}/tech-env", json={
        "language": "Python", "version": "3.12", "framework": "FastAPI, Playwright", "runtime": "uv", "database": "PostgreSQL 17",
        "os": "macOS / Linux", "platform": "사내 테스트 서버", "network": "폐쇄망 (외부 인터넷 차단)",
        "conventions": "타입 힌트 필수, any 금지, SQL은 바인딩 파라미터로만 작성, 비밀번호·키는 코드에 넣지 않고 환경 변수로",
        "approved_libraries": ["httpx", "pydantic", "sqlalchemy", "playwright", "openpyxl"]}))
    log("프로젝트 2개 · 단계 · 구성원 · 기술 환경")

    # ---- 회의 3건 (합성 음성, 실제 로컬 AI 처리) ------------------------------------------------------------
    work = Path(tempfile.mkdtemp(prefix="lawa-demo-"))
    scs = {"m1": tts_friendly(dataclasses.replace(FIRST, meeting_date="2026-12-01")), "mb": dataclasses.replace(DECOY, meeting_date="2026-12-03"),
           "m2": tts_friendly(dataclasses.replace(SECOND, meeting_date="2026-12-08")), "live": dataclasses.replace(SHORT, meeting_date="2026-12-14")}
    audio = {}
    for k, sc in scs.items():
        (work / k).mkdir()
        audio[k] = synthesize(sc, work / k)[0]
    shutil.copy(audio["live"], DESKTOP_AUDIO)
    log(f"합성 음성 4개 · 라이브용 → {DESKTOP_AUDIO}")
    m1 = run_meeting(pm, scs["m1"], pa, audio["m1"])
    log(f"  1차 회의 프로젝트 메모리 승인 {approve_memory(pm, m1)}건")
    mb = run_meeting(pm, scs["mb"], pb, audio["mb"])
    approve_memory(pm, mb)
    m2 = run_meeting(pm, scs["m2"], pa, audio["m2"])
    log("  2차 회의 메모리 제안은 승인하지 않음 (시연 장면 4)")

    # ---- 요구사항 · 승인 ----------------------------------------------------------------------------------
    pl = c["pl"]
    req_defs = [
        ("상품설명서 자동 검증", "상품설명서의 보험료·보장 내용을 상품 기준 정보와 자동 대조한다", "불일치 항목이 위치와 함께 보고된다", "HIGH"),
        ("CheckMATE 오류 자동 재검증", "CheckMATE 검증 오류를 수정 패치 후 일괄 재검증한다", "재검증 결과가 오류별 통과·실패로 기록된다", "HIGH"),
        ("약관 대조 자동화", "약관 최종본과 상품 기준 정보를 조항 단위로 대조한다", "변경 조항이 강조 표시된다", "HIGH"),
        ("테스트 결과 보고서 자동 생성", "테스트 결과를 고객사 양식의 보고서로 만든다", "보고서가 DOCX로 내려받아진다", "MEDIUM"),
        ("RPA 봇 실행 일정 관리", "RPA 봇의 실행 일정을 화면에서 조정한다", "변경한 일정이 다음 실행에 반영된다", "MEDIUM"),
        ("테스트 서버 동시 실행", "여러 상품 테스트를 동시에 실행한다", "5개 상품을 동시에 실행해도 실패하지 않는다", "LOW"),
    ]
    reqs = [must(pl.post(f"/api/projects/{pa}/requirements", json={"title": t, "description": d, "acceptance_criteria": ac, "priority": p}), 201)
            for t, d, ac, p in req_defs]
    for x in reqs[:4]:
        must(pl.post(f"/api/requirements/{x['id']}/transition", json={"to": "REVIEW"}))
        ap = must(pl.post(f"/api/requirements/{x['id']}/request-approval"), 201)["approval_id"]
        must(pm.post(f"/api/approvals/{ap}/approve"))
    must(pl.post(f"/api/requirements/{reqs[0]['id']}/transition", json={"to": "IN_PROGRESS"}))
    must(pl.post(f"/api/requirements/{reqs[4]['id']}/transition", json={"to": "REVIEW"}))
    for x in reqs[:3]:
        must(pl.post(f"/api/projects/{pa}/links", json={"source_type": "REQUIREMENT", "source_id": x["id"], "relation_type": "DERIVED_FROM",
                                                        "target_type": "MEETING", "target_id": m1}), 201)
    log("요구사항 6건 (승인 4 · 검토 1 · 초안 1), 근거 회의 연결 3건")

    # ---- WBS · 선후행 · 기준 일정 · 진척 -------------------------------------------------------------------
    def item(title, s, e, who=None, parent=None, phase=None, kind="TASK", pos=None):
        body = {"title": title, "planned_start": s, "planned_end": e, "kind": kind}
        if who:
            body["assignee_user_id"] = uid[who]
        if parent:
            body["parent_id"] = parent
        if phase:
            body["phase_id"] = ph_id[phase]
        if pos is not None:
            body["position"] = pos
        return must(pl.post(f"/api/projects/{pa}/wbs", json=body), 201)["id"]

    w = {}
    w["1"] = item("분석", "2026-11-02", "2026-11-20", phase="분석", pos=0)
    w["1.1"] = item("현행 테스트 프로세스 분석", "2026-11-02", "2026-11-13", "pl", w["1"], "분석")
    w["1.2"] = item("요구사항 정의", "2026-11-09", "2026-11-20", "pl", w["1"], "분석")
    w["2"] = item("설계", "2026-11-23", "2026-12-11", phase="설계", pos=1)
    w["2.1"] = item("자동화 시나리오 설계", "2026-11-23", "2026-12-04", "pl", w["2"], "설계")
    w["2.2"] = item("화면 설계", "2026-11-30", "2026-12-11", "qa", w["2"], "설계")
    w["3"] = item("개발", "2026-12-07", "2027-01-22", phase="개발", pos=2)
    w["3.1"] = item("상품설명서 검증 모듈", "2026-12-07", "2026-12-24", "dev", w["3"], "개발")
    w["3.2"] = item("CheckMATE 재검증 자동화", "2026-12-07", "2026-12-31", "dev", w["3"], "개발")
    w["3.3"] = item("약관 대조 모듈", "2026-12-21", "2027-01-08", "dev", w["3"], "개발")
    w["3.4"] = item("테스트 결과 보고서 생성", "2027-01-04", "2027-01-22", "dev", w["3"], "개발")
    w["4"] = item("테스트", "2027-01-25", "2027-02-24", phase="테스트", pos=3)
    w["4.1"] = item("통합 테스트", "2027-01-25", "2027-02-12", "qa", w["4"], "테스트")
    w["4.2"] = item("인수 테스트", "2027-02-15", "2027-02-24", "qa", w["4"], "테스트")
    w["M"] = item("서비스 오픈", "2027-02-26", "2027-02-26", kind="MILESTONE", phase="이행", pos=4)
    for p_, s_ in (("1.2", "2.1"), ("2.1", "3.1"), ("2.2", "3.1"), ("2.1", "3.2"), ("3.1", "3.3"), ("3.3", "3.4"), ("3.2", "4.1"),
                   ("3.4", "4.1"), ("4.1", "4.2"), ("4.2", "M")):
        must(pl.post(f"/api/projects/{pa}/wbs-dependencies", json={"predecessor_id": w[p_], "successor_id": w[s_]}), 201)
    must(pm.post(f"/api/projects/{pa}/wbs/baseline"))
    progress = {"1.1": (100, "DONE", "2026-11-02", "2026-11-13"), "1.2": (100, "DONE", "2026-11-09", "2026-11-20"),
                "2.1": (100, "DONE", "2026-11-23", "2026-12-04"), "2.2": (60, "IN_PROGRESS", "2026-11-30", None),
                "3.1": (45, "IN_PROGRESS", "2026-12-07", None), "3.2": (15, "IN_PROGRESS", "2026-12-08", None)}
    for k, (pg, st, s, e) in progress.items():
        body = {"progress": pg, "status": st, "actual_start": s} | ({"actual_end": e} if e else {})
        must(pl.patch(f"/api/wbs/{w[k]}", json=body))
    for wk, rq in (("3.1", 0), ("3.2", 1), ("3.3", 2)):
        must(pl.post(f"/api/projects/{pa}/links", json={"source_type": "WBS", "source_id": w[wk], "relation_type": "IMPLEMENTS",
                                                        "target_type": "REQUIREMENT", "target_id": reqs[rq]["id"]}), 201)
    log("WBS 15개(요약 4 · 마일스톤 1) · 선후행 10 · 기준 일정 · 진척 (화면 설계 지연), 구현 연결 3건")

    # ---- 산출물 · 업무 문서 --------------------------------------------------------------------------------
    types = must(pl.get(f"/api/projects/{pa}/deliverable-types"))
    tid = lambda word: next(t["id"] for t in types if word in t["name"])  # noqa: E731
    spec = "\n".join(["# 방카슈랑스 테스트 자동화 요구사항 정의서", "", *[f"## REQ-{i + 1:03d} {t}\n\n{d}\n\n인수 기준: {ac}\n" for i, (t, d, ac, _) in enumerate(req_defs)]])
    d1 = must(pl.post(f"/api/projects/{pa}/deliverables", json={"title": "요구사항 정의서", "type_id": tid("요구사항"), "due_date": "2026-11-20",
                                                                "author_user_id": uid["pl"], "approver_user_id": uid["pm"]}), 201)
    must(pl.post(f"/api/deliverables/{d1['id']}/versions", files={"file": ("요구사항정의서_v1.md", io.BytesIO(spec.encode()), "text/markdown")},
                 data={"note": "고객 검토 반영본"}), 201)
    for to in ("WRITING", "REVIEW"):
        pl.post(f"/api/deliverables/{d1['id']}/transition", json={"to": to})
    ap = must(pl.post(f"/api/deliverables/{d1['id']}/request-approval"), 201)["approval_id"]
    must(pm.post(f"/api/approvals/{ap}/approve"))
    d2 = must(pl.post(f"/api/projects/{pa}/deliverables", json={"title": "자동화 화면 설계서", "type_id": tid("설계"), "due_date": "2026-12-11",
                                                                "author_user_id": uid["qa"], "approver_user_id": uid["pm"]}), 201)
    c["qa"].post(f"/api/deliverables/{d2['id']}/transition", json={"to": "WRITING"})
    must(pl.post(f"/api/projects/{pa}/deliverables", json={"title": "통합 테스트 계획서", "type_id": tid("테스트 계획"), "due_date": "2027-01-15",
                                                           "author_user_id": uid["qa"], "approver_user_id": uid["pm"]}), 201)
    guide = ("# CheckMATE 오류 조치 가이드\n\n## 날짜 형식 오류\nCheckMATE의 날짜 형식 오류는 상품 기준 정보의 날짜가 YYYYMMDD가 아닌 YYYY-MM-DD로 들어올 때 발생한다. "
             "변환 패치(v2.3.1) 적용 후 전체 재검증한다.\n\n## 금액 반올림 오류\n보험료 금액은 원 단위 사사오입으로 계산한다(2차 주간 회의 결정). "
             "기존 절사 기준으로 만든 기대값은 다시 생성해야 한다.\n\n## 재검증 절차\n1. 패치 적용 2. 오류 목록 추출 3. 상품별 재실행 4. 결과를 주간 회의에 공유\n")
    up = must(c["dev"].post(f"/api/projects/{pa}/documents", files={"file": ("CheckMATE_오류조치가이드.md", io.BytesIO(guide.encode()), "text/markdown")}), 201)
    wait(lambda: c["dev"].get(f"/api/knowledge-documents/{up['id']}").json(), lambda x: bool(x.get("indexed_at")), timeout=300)
    log("산출물 3건 (승인 · 작성 중/지연 · 작성 예정), 업무 문서 1건 색인")

    # ---- 테스트 · 결함 -------------------------------------------------------------------------------------
    qa = c["qa"]
    cases = [must(qa.post(f"/api/projects/{pa}/test-cases", json={"title": f"{reqs[i]['title']} 확인", "requirement_ids": [reqs[i]["id"]],
                                                                    "expected": req_defs[i][2]}), 201) for i in range(3)]
    run = must(qa.post(f"/api/projects/{pa}/test-runs", json={"name": "단위·통합 테스트 1차", "case_ids": [x["id"] for x in cases]}), 201)
    must(qa.post(f"/api/test-runs/{run['id']}/transition", json={"to": "IN_PROGRESS"}))
    must(qa.post(f"/api/test-runs/{run['id']}/results", json={"test_case_id": cases[0]["id"], "result": "PASS"}), 201)
    fail = must(qa.post(f"/api/test-runs/{run['id']}/results", json={"test_case_id": cases[1]["id"], "result": "FAIL",
                                                                     "note": "날짜 형식 변환 후에도 23건 중 2건이 실패"}), 201)
    df = must(qa.post(f"/api/projects/{pa}/defects", json={"title": "CheckMATE 재검증 2건 실패 (원인 미상)", "severity": "MAJOR",
                                                           "found_in_result_id": fail["recorded"]["id"], "assignee_user_id": uid["dev"]}), 201)
    must(qa.post(f"/api/defects/{df['id']}/transition", json={"to": "OPEN"}))
    log("테스트 케이스 3 · 차수 1 (통과 1 · 실패 1 · 미실행 1) · 결함 1")

    # ---- 변경 요청 (영향 확정, 승인 전) -------------------------------------------------------------------
    cr = must(pl.post(f"/api/projects/{pa}/change-requests", json={
        "title": "변액보험 상품 3종 상품설명서 검증 범위 추가", "cr_type": "SCOPE_ADD", "reason": "고객사 요청 (12/08 주간 회의 후 메일)",
        "requester_name": "한빛생명 상품팀", "estimated_days": 7, "before_text": "방카슈랑스 12개 상품", "after_text": "방카슈랑스 12개 + 변액보험 3개 상품",
        "targets": [{"type": "REQUIREMENT", "id": reqs[0]["id"]}]}), 201)
    must(pl.post(f"/api/change-requests/{cr['id']}/transition", json={"to": "SUBMITTED"}))
    must(pl.post(f"/api/change-requests/{cr['id']}/analyze"))
    for im in must(pl.get(f"/api/change-requests/{cr['id']}"))["impacts"]:
        must(pl.patch(f"/api/change-impacts/{im['id']}", json={"status": "CONFIRMED", "description": "변액보험 상품 기준 정보·검증 규칙 추가"}))
    must(pl.post(f"/api/change-requests/{cr['id']}/transition", json={"to": "REVIEW"}))
    log("변경 요청 CR-001 (검토 중, 영향 확정)")

    # ---- 주간 업무보고 (로컬 LLM) --------------------------------------------------------------------------
    t0 = time.time()
    rr = must(pm.post("/api/reports", json={"kind": "WEEKLY", "project_ids": [pa], "period_start": "2026-12-07", "period_end": "2026-12-13"}), 202)
    rep = wait(lambda: must(pm.get(f"/api/reports/{rr['id']}")), lambda x: x.get("generation") != "PENDING")
    if rep.get("generation") == "READY":
        must(pm.post(f"/api/reports/{rr['id']}/finalize"))
    log(f"주간 업무보고: {rep.get('generation')} ({time.time() - t0:.0f}초) {rep.get('generation_message') or ''}")
    log(f"완료. 회의 id: 1차 {m1} · 2차 {m2} · VUL {mb}")


if __name__ == "__main__":
    main()
