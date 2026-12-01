"""Role-based workspace PHASE 9: every API added by PHASES 1–8, for every role, in its own project and in a project the
user is not in. The routes declared "login" check the project themselves (test_si_k_routes covers the guarded ones), so
this table is the proof that they refuse what they should — and allow what each role is meant to do.

Expected codes: a number, or a set of acceptable ones ({403, 404}: either answer is a refusal that shows nothing).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.ai import registry
from app.models import Defect, KnowledgeChunk, KnowledgeDocument, Meeting, ActionItem, TestCase, TestResult, TestRun, WbsItem
from tests.test_chat import FakeChatLLM
from tests.test_si_access import uid, user_client

ROLES = ("PM", "PL", "DEVELOPER", "TESTER", "MEMBER")
NO = {403, 404}


@pytest.fixture
def fake():
    registry.use_llm(FakeChatLLM())
    yield
    registry._llm = None  # noqa: SLF001


def _objects(db, pid: str, tag: str) -> dict:
    w = WbsItem(project_id=pid, title=f"{tag} WBS", status="IN_PROGRESS")
    m = Meeting(title=f"{tag} 회의", meeting_date=datetime.now(UTC).date(), project_id=pid, created_by="tester")
    db.add_all([w, m])
    db.flush()
    t = ActionItem(meeting_id=m.id, project_id=pid, task=f"{tag} 업무", assignee="x", deadline="", status="PENDING", evidence="", timestamp="")
    c = TestCase(project_id=pid, tc_no=1, tc_code="TC-001", title=f"{tag} 케이스", steps=["a"], created_by="tester")
    run = TestRun(project_id=pid, name=f"{tag} 차수", status="IN_PROGRESS", created_by="tester")
    db.add_all([t, c, run])
    db.flush()
    res = TestResult(project_id=pid, test_run_id=run.id, test_case_id=c.id, result="FAIL", executed_at=datetime.now(UTC), note="x")
    db.add(res)
    db.flush()
    d = Defect(project_id=pid, df_no=1, df_code="DF-001", title=f"{tag} 결함", status="RESOLVED", resolution="고침", found_in_result_id=res.id,
               resolved_at=datetime.now(UTC), created_by="tester")
    doc = KnowledgeDocument(project_id=pid, title=f"{tag} 문서", original_filename="a.txt", stored_path=f"x/{tag}.txt", file_type="txt", mime_type="text/plain",
                            size_bytes=1, sha256=tag.encode().hex().ljust(64, "0")[:64], text_status="EXTRACTED", chunk_count=1, uploaded_by="someone-else")
    db.add_all([d, doc])
    db.flush()
    db.add(KnowledgeChunk(document_id=doc.id, project_id=pid, position=0, text=f"{tag} 본문"))
    db.commit()
    return {"pid": pid, "wbs": w.id, "task": t.id, "defect": d.id, "run": run.id, "doc": doc.id}


@pytest.fixture
def world(client, db):
    A = client.post("/api/projects", json={"name": "권한 A", "project_code": "PMA"}).json()["id"]
    B = client.post("/api/projects", json={"name": "권한 B", "project_code": "PMB"}).json()["id"]
    users = {r: user_client(db, f"p9{r.lower()}") for r in ROLES}
    for r in ROLES:
        assert client.post(f"/api/projects/{A}/members", json={"user_id": uid(db, f"p9{r.lower()}"), "project_role": r}).status_code == 201
    users["OUTSIDER"] = user_client(db, "p9out")
    users["ADMIN"] = client
    return {"A": _objects(db, A, "A"), "B": _objects(db, B, "B"), "users": users}


ALL_IN = {r: 200 for r in ROLES} | {"OUTSIDER": NO, "ADMIN": 200}


def cases(o: dict) -> list[tuple[str, str, str, dict | None, dict]]:
    """(name, method, path, json body, expected per role) on the objects `o` of one project."""
    pid = o["pid"]
    lead = {"PM": 200, "PL": 200, "DEVELOPER": 403, "TESTER": 403, "MEMBER": 403, "OUTSIDER": NO, "ADMIN": 200}
    created = lambda code: {r: code for r in ROLES} | {"OUTSIDER": NO, "ADMIN": code}  # noqa: E731
    return [
        ("업무 상세", "GET", f"/api/work/WBS/{o['wbs']}", None, ALL_IN),
        ("업무 상세(회의 업무)", "GET", f"/api/work/TASK/{o['task']}", None, ALL_IN),
        ("업무 상세(결함)", "GET", f"/api/work/DEFECT/{o['defect']}", None, ALL_IN),
        ("업무 상세(차수)", "GET", f"/api/work/TEST/{o['run']}", None, ALL_IN),
        ("업무 기록 쓰기", "POST", f"/api/work/WBS/{o['wbs']}/logs", {"kind": "COMMENT", "body": "확인"}, created(201)),
        ("AI 패널 상태", "GET", f"/api/work/WBS/{o['wbs']}/ai", None, ALL_IN),
        ("AI 패널 질문", "POST", f"/api/work/WBS/{o['wbs']}/ai", {"content": "요약해 줘"}, created(202)),
        ("기술 환경 보기", "GET", f"/api/projects/{pid}/tech-env", None, ALL_IN),
        ("기술 환경 편집", "PUT", f"/api/projects/{pid}/tech-env", {"language": "Java"}, lead),
        ("개발 지원(유사 장애)", "POST", "/api/dev/assist", {"project_id": pid, "mode": "SIMILAR", "request": "결함"}, created(202)),
        ("지식 검증", "POST", f"/api/knowledge-documents/{o['doc']}/verify", {"verified": True}, lead),
        ("테스트 수행 화면", "GET", f"/api/test-runs/{o['run']}/execute", None, ALL_IN),
        ("커버리지", "GET", f"/api/projects/{pid}/quality/coverage", None, ALL_IN),
        ("재검증 대기", "GET", f"/api/quality/retest?project={pid}", None, ALL_IN),
        ("내 업무보고 만들기", "POST", "/api/me/reports", {"kind": "DAILY_PERSONAL", "project_id": pid}, created(202)),  # ADMIN may report its own work in any project it names
        ("개발자 대시보드", "GET", f"/api/workspace/developer?project={pid}", None, ALL_IN),
        ("QA 대시보드", "GET", f"/api/workspace/qa?project={pid}", None, ALL_IN),
        ("PL 대시보드", "GET", f"/api/workspace/pl?project={pid}", None, ALL_IN),
        ("내 업무", "GET", f"/api/workspace/my-work?project={pid}", None, ALL_IN),
        ("내 일정", "GET", f"/api/workspace/my-schedule?project={pid}", None, ALL_IN),
        ("내 권한", "GET", f"/api/me/access?project_id={pid}", None, ALL_IN),
    ]


def _check(world, project: str, expect_for) -> list[str]:
    bad = []
    for name, method, path, body, expected in cases(world[project]):
        for role, c in world["users"].items():
            want = expect_for(role, expected)
            res = c.request(method, path, json=body)
            if not (res.status_code in want if isinstance(want, set) else res.status_code == want):
                bad.append(f"{project} · {name} · {role}: {res.status_code} (기대 {want}) {res.text[:80]}")
    return bad


def test_every_role_in_its_own_project(world, fake):
    assert _check(world, "A", lambda role, expected: expected[role]) == []


def test_nobody_but_the_admin_reaches_another_project(world, fake):
    """Project B has no members: every role except ADMIN gets a refusal that shows nothing (ADMIN keeps its usual reach,
    except personal reports, which need a project role)."""
    def expect(role, expected):
        if role == "ADMIN":
            return expected["ADMIN"]
        return NO
    assert _check(world, "B", expect) == []


def test_personal_drafts_and_logs_stay_private(world, fake):
    u = world["users"]
    rid = u["DEVELOPER"].post("/api/me/reports", json={"kind": "DAILY_PERSONAL", "project_id": world["A"]["pid"]}).json()["id"]
    for role in ("PM", "PL", "TESTER", "MEMBER", "OUTSIDER", "ADMIN"):
        assert u[role].get(f"/api/reports/{rid}").status_code == 404, role
    log = u["DEVELOPER"].post(f"/api/work/WBS/{world['A']['wbs']}/logs", json={"body": "내 기록"}).json()["id"]
    for role in ("PM", "PL", "TESTER", "MEMBER", "ADMIN"):
        assert u[role].delete(f"/api/work-logs/{log}").status_code == 403, role  # only the author removes it
    assert u["OUTSIDER"].delete(f"/api/work-logs/{log}").status_code == 404
    sid = u["DEVELOPER"].post("/api/dev/assist", json={"project_id": world["A"]["pid"], "mode": "SIMILAR", "request": "결함"}).json()["session_id"]
    for role in ("PM", "PL", "TESTER", "MEMBER", "OUTSIDER", "ADMIN"):
        assert u[role].get(f"/api/chat/sessions/{sid}").status_code == 404, role  # an AI conversation is its owner's only
