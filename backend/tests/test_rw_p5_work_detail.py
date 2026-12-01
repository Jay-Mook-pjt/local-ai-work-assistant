"""Role-based workspace PHASE 5: a work item's screen (GET /api/work/{kind}/{id}), work logs, DOCUMENT links and the AI panel.

Nothing from another project or an invisible project appears; AI gets the item and its CONFIRMED links only, and only
with ai.context; the AI never changes a record."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.ai import registry
from app.core import access
from app.models import (ActionItem, AuditLog, ChatSession, Defect, KnowledgeChunk, KnowledgeDocument, Meeting, Requirement, TestCase, TestResult, TestRun,
                        TraceabilityLink, User, WbsItem, WorkLog)
from app.services.si import trace
from tests.test_chat import FakeChatLLM
from tests.test_si_access import uid, user_client

TODAY = date.today()
ALL = frozenset(access.PROJECT_ROLES)


def _doc(db, pid, title):
    d = KnowledgeDocument(project_id=pid, title=title, original_filename=f"{title}.txt", stored_path=f"x/{title}.txt", file_type="txt", mime_type="text/plain",
                          size_bytes=10, sha256="0" * 64, text_status="EXTRACTED", chunk_count=1)
    db.add(d)
    db.flush()
    db.add(KnowledgeChunk(document_id=d.id, project_id=pid, position=0, text=f"{title} 본문: 결제 응답은 3초 안에 와야 한다."))
    return d


@pytest.fixture
def w(client, db):
    """A: dev (DEVELOPER, 홍개발, assignee of WBS 결제 API), pl (PL), qa (TESTER). B: admin only. out: no project."""
    ids = {k: client.post("/api/projects", json={"name": f"{k} 상세", "project_code": f"WD{k}"}).json()["id"] for k in "AB"}
    cs = {n: user_client(db, n) for n in ("dev", "pl", "qa", "out")}
    db.get(User, uid(db, "dev")).display_name = "홍개발"
    db.commit()
    A, B = ids["A"], ids["B"]
    for n, role in (("dev", "DEVELOPER"), ("pl", "PL"), ("qa", "TESTER")):
        assert client.post(f"/api/projects/{A}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    dev = uid(db, "dev")
    wb = WbsItem(project_id=A, title="결제 API", assignee_user_id=dev, assignee_name="홍개발", planned_start=TODAY - timedelta(days=2),
                 planned_end=TODAY + timedelta(days=3), status="IN_PROGRESS", progress=40, description="PG사 결제 승인 연동")
    wb_b = WbsItem(project_id=B, title="B 비밀 작업", assignee_user_id=dev, status="IN_PROGRESS")
    req = Requirement(project_id=A, req_no=1, req_code="REQ-001", title="결제 응답 3초", description="결제 승인 응답은 3초 이내", status="APPROVED",
                      created_by="pl", current_version=2)
    db.add_all([wb, wb_b, req])
    db.flush()
    tc = TestCase(project_id=A, tc_no=1, tc_code="TC-001", title="결제 시간 초과", steps=["결제 요청", "5초 대기"], expected="시간 초과 안내", created_by="qa")
    run = TestRun(project_id=A, name="1차 통합", status="IN_PROGRESS", owner_user_id=uid(db, "qa"), owner_name="qa", created_by="qa")
    db.add_all([tc, run])
    db.flush()
    res = TestResult(project_id=A, test_run_id=run.id, test_case_id=tc.id, result="FAIL", executed_at=datetime.now(UTC))
    db.add(res)
    db.flush()
    df = Defect(project_id=A, df_no=1, df_code="DF-001", title="시간 초과 안내 없음", status="OPEN", found_in_result_id=res.id, created_by="qa")
    doc_a, doc_b = _doc(db, A, "결제 설계서"), _doc(db, B, "B 기밀 문서")
    m = Meeting(title="결제 회의", meeting_date=TODAY, project_id=A, created_by="pl")
    db.add_all([df, m])
    db.flush()
    task = ActionItem(meeting_id=m.id, project_id=A, task="결제 오류 문구 정리", assignee="홍개발", deadline="", status="PENDING", evidence="", timestamp="")
    db.add(task)
    db.add_all([
        TraceabilityLink(project_id=A, source_type="WBS", source_id=wb.id, target_type="REQUIREMENT", target_id=req.id, relation_type="IMPLEMENTS", created_by="pl"),
        TraceabilityLink(project_id=A, source_type="TEST_CASE", source_id=tc.id, target_type="REQUIREMENT", target_id=req.id, relation_type="VALIDATES",
                         created_by="qa"),
    ])
    db.commit()
    return {**ids, **cs, "wbs": wb.id, "wbs_b": wb_b.id, "req": req.id, "tc": tc.id, "run": run.id, "defect": df.id, "doc_a": doc_a.id, "doc_b": doc_b.id,
            "task": task.id, "meeting": m.id}


@pytest.fixture
def fake():
    f = FakeChatLLM(answer="결제 승인 응답은 3초 이내여야 합니다 [S2].", general="AI 제안: 시간 초과 시 재시도 1회 후 안내 문구를 보여 주세요.")
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


# ---- detail --------------------------------------------------------------------------------------------------------------------


def test_detail_has_item_links_tests_and_history(w):
    dev = w["dev"]
    assert dev.patch(f"/api/wbs/{w['wbs']}", json={"progress": 60}).status_code == 200
    d = dev.get(f"/api/work/WBS/{w['wbs']}").json()
    assert (d["title"], d["status_label"], d["progress"], d["mine"], d["project"]["code"]) == ("결제 API", "진행 중", 60, True, "WDA")
    assert {m["to"] for m in d["moves"]} == {"NOT_STARTED", "ON_HOLD", "DONE"} and d["source_href"].endswith("?tab=wbs")
    req = next(x for x in d["links"] if x["other"]["type"] == "REQUIREMENT")
    assert req["relation_label"] == "구현" and req["other"]["href"] == f"/projects/{w['A']}?tab=requirements"
    # the requirement's test case (2 hops) with its last result, and the defect found by it
    assert [(c["code"], c["result_label"], c["via"]) for c in d["tests"]["cases"]] == [("TC-001", "실패", ["REQ-001"])]
    assert [(x["code"], x["via"], x["href"]) for x in d["tests"]["defects"]] == [("DF-001", ["테스트에서 발견"], f"/me/tasks/DEFECT/{w['defect']}")]
    change = next(e for e in d["timeline"] if e["type"] == "CHANGE")
    assert (change["what"], change["old"], change["new"], change["by"]) == ("진척률", "40%", "60%", "홍개발")
    assert d["can"] == {"log": True, "link": True, "ai": True}


def test_detail_of_each_kind_and_who_may_move(w):
    t = w["dev"].get(f"/api/work/TASK/{w['task']}").json()
    assert t["kind_label"] == "회의 업무" and t["by_name"] and t["mine"] and {m["to"] for m in t["moves"]} == {"IN_PROGRESS", "BLOCKED", "COMPLETED"}
    assert any(f["label"] == "나온 회의" and f["href"] == f"/meetings/{w['meeting']}" for f in t["facts"])
    run = w["qa"].get(f"/api/work/TEST/{w['run']}").json()
    assert run["tests"]["counts"]["FAIL"] == 1 and [x["code"] for x in run["tests"]["defects"]] == ["DF-001"] and run["can"]["link"] is False
    df = w["qa"].get(f"/api/work/DEFECT/{w['defect']}").json()
    assert {m["to"] for m in df["moves"]} >= {"IN_PROGRESS"}  # the tester manages defects
    assert w["dev"].get(f"/api/work/DEFECT/{w['defect']}").json()["moves"] == []  # not assigned to dev, no defect.manage
    assert w["pl"].get(f"/api/work/WBS/{w['wbs']}").json()["moves"] != []  # wbs.edit
    assert w["qa"].get(f"/api/work/WBS/{w['wbs']}").json()["moves"] == []  # neither assignee nor wbs.edit


def test_detail_is_hidden_outside_the_users_projects(client, w):
    assert w["out"].get(f"/api/work/WBS/{w['wbs']}").status_code == 404
    assert w["dev"].get(f"/api/work/WBS/{w['wbs_b']}").status_code == 404  # assigned to dev, but in project B
    assert w["dev"].get(f"/api/work/WBS/{'0' * 32}").status_code == 404
    assert w["dev"].get(f"/api/work/REQUIREMENT/{w['req']}").status_code == 422
    assert w["dev"].get("/api/work/WBS/not-an-id").status_code == 422
    assert client.get(f"/api/work/WBS/{w['wbs_b']}").status_code == 200  # ADMIN sees every project


def test_my_work_items_open_the_detail_screen(w):
    items = w["dev"].get("/api/workspace/my-work").json()["items"]
    wbs = next(i for i in items if i["kind"] == "WBS")
    assert wbs["href"] == f"/me/tasks/WBS/{w['wbs']}" and wbs["source_href"] == f"/projects/{w['A']}?tab=wbs"


# ---- documents as traceability objects -------------------------------------------------------------------------------------------


def test_document_links_stay_in_the_project(client, w):
    dev, A = w["dev"], w["A"]
    rules = client.get("/api/trace/rules").json()
    assert {"type": "DOCUMENT", "label": "문서", "available": True} in rules["types"]
    assert [o["label"] for o in dev.get(f"/api/projects/{A}/trace/objects", params={"type": "DOCUMENT"}).json()] == ["결제 설계서"]
    r = dev.post(f"/api/projects/{A}/links", json={"source_type": "WBS", "source_id": w["wbs"], "relation_type": "EVIDENCED_BY", "target_type": "DOCUMENT",
                                                   "target_id": w["doc_a"]})
    assert r.status_code == 201, r.text
    r = dev.post(f"/api/projects/{A}/links", json={"source_type": "WBS", "source_id": w["wbs"], "relation_type": "RELATED_TO", "target_type": "DOCUMENT",
                                                   "target_id": w["doc_b"]})
    assert r.status_code == 422 and "같은 프로젝트" in r.json()["detail"]
    doc = next(x for x in dev.get(f"/api/work/WBS/{w['wbs']}").json()["links"] if x["other"]["type"] == "DOCUMENT")
    assert (doc["other"]["label"], doc["other"]["href"]) == ("결제 설계서", f"/documents?doc={w['doc_a']}")


# ---- work logs ---------------------------------------------------------------------------------------------------------------------


def test_work_logs(client, db, w):
    dev, qa = w["dev"], w["qa"]
    url = f"/api/work/WBS/{w['wbs']}/logs"
    c = dev.post(url, json={"kind": "COMMENT", "body": "PG 테스트 키 받음"})
    assert c.status_code == 201 and (c.json()["by"], c.json()["kind_label"], c.json()["mine"]) == ("홍개발", "댓글", True)
    code = dev.post(url, json={"kind": "CODE_REF", "body": "승인 요청 부분", "ref_path": "src/pay/approve.py:42"}).json()
    assert code["ref_path"] == "src/pay/approve.py:42"
    assert dev.post(url, json={"kind": "COMMENT", "body": "   "}).status_code == 422
    assert dev.post(url, json={"kind": "CODE_REF", "body": "경로 없음"}).status_code == 422
    assert dev.post(url, json={"kind": "CODE_REF", "ref_path": "https://example.com/x"}).status_code == 422
    assert dev.post(url, json={"kind": "CODE_REF", "ref_path": "a\nb"}).status_code == 422
    assert dev.post(url, json={"kind": "WORK", "body": "x" * 4001}).status_code == 422
    assert w["out"].post(url, json={"body": "남의 프로젝트"}).status_code == 404
    assert qa.post(url, json={"kind": "WORK", "body": "재현 확인"}).status_code == 201  # every role writes logs
    assert qa.delete(f"/api/work-logs/{c.json()['id']}").status_code == 403  # only the author removes
    assert w["out"].delete(f"/api/work-logs/{c.json()['id']}").status_code == 404
    assert dev.delete(f"/api/work-logs/{c.json()['id']}").status_code == 204
    timeline = dev.get(f"/api/work/WBS/{w['wbs']}").json()["timeline"]
    logs = [(e["kind"], e["by"]) for e in timeline if e["type"] == "LOG"]
    assert logs == [("WORK", "qa"), ("CODE_REF", "홍개발")]  # newest first; the removed one is gone
    assert db.get(WorkLog, c.json()["id"]).deleted_at is not None  # but the row stays
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "WORK_LOG_DELETE")) is not None


def test_work_log_permission_is_checked(db, w, monkeypatch):
    monkeypatch.setitem(access.PERMISSIONS, "worklog.write", frozenset(ALL - {"TESTER"}))
    assert w["qa"].post(f"/api/work/WBS/{w['wbs']}/logs", json={"body": "기록"}).status_code == 403
    assert w["qa"].get(f"/api/work/WBS/{w['wbs']}").json()["can"]["log"] is False


# ---- AI panel ------------------------------------------------------------------------------------------------------------------------


def test_ai_panel_answers_with_the_item_as_context(client, db, w, fake):
    dev = w["dev"]
    trace.create_link(db, w["A"], source_type="WBS", source_id=w["wbs"], relation="RELATED_TO", target_type="DOCUMENT", target_id=w["doc_a"], by="ai",
                      origin="AI", confidence=0.4)  # a PROPOSED link: never given to the AI
    assert dev.get(f"/api/work/WBS/{w['wbs']}/ai").json() == {"session_id": None, "allowed": True}
    r = dev.post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "이 업무에서 고려할 예외 처리를 제안해 줘"})
    assert r.status_code == 202, r.text
    sid = r.json()["session_id"]
    s = dev.get(f"/api/chat/sessions/{sid}").json()
    ans = s["messages"][1]
    assert ans["status"] == "DONE" and ans["mode"] == "AI" and ans["general_knowledge"].startswith("AI 제안")
    assert (s["context_type"], s["context_id"], s["project_id"]) == ("WBS", w["wbs"], w["A"])
    kinds = [x["kind"] for x in ans["sources"]]
    assert kinds[:2] == ["WORK", "REQUIREMENT"] and "TESTS" in kinds and ans["sources"][0]["link"] == {"type": "work", "kind": "WBS", "id": w["wbs"]}
    assert "업무 지원 AI" in fake.calls[-1]["system"] and "AI 제안" in fake.calls[-1]["system"]  # its own prompt; the chat prompt is unchanged
    prompt = fake.calls[-1]["user"]
    assert "<current_work>" in prompt and "개발자" in prompt and "결제 API" in prompt and "결제 승인 응답은 3초 이내" in prompt
    assert "결제 설계서" not in prompt and "B 기밀" not in prompt and "B 비밀" not in prompt  # proposed link / other project
    # the same conversation is used again, and its project cannot be changed
    assert dev.get(f"/api/work/WBS/{w['wbs']}/ai").json()["session_id"] == sid
    assert dev.post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "요구사항 변경 내용 요약해 줘"}).json()["session_id"] == sid
    assert dev.patch(f"/api/chat/sessions/{sid}", json={"project_id": w["B"]}).status_code in (403, 404, 422)
    assert db.scalar(select(ChatSession.project_id).where(ChatSession.id == sid)) == w["A"]
    # nothing was changed by the answer
    assert db.scalar(select(WbsItem.status).where(WbsItem.id == w["wbs"])) == "IN_PROGRESS"


def test_ai_panel_needs_ai_context(db, w, fake, monkeypatch):
    dev = w["dev"]
    assert w["out"].post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "요약"}).status_code == 404
    sid = dev.post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "요약해 줘"}).json()["session_id"]
    monkeypatch.setitem(access.PERMISSIONS, "ai.context", frozenset(ALL - {"DEVELOPER"}))
    assert dev.post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "요약"}).status_code == 403
    assert dev.get(f"/api/work/WBS/{w['wbs']}/ai").json()["allowed"] is False
    # a question asked through the chat screen in that conversation is checked again at answer time
    n = len(fake.calls)
    assert dev.post(f"/api/chat/sessions/{sid}/messages", json={"content": "다시 요약"}).status_code == 202
    last = dev.get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert last["mode"] == "RULE" and last["content"].startswith("확인 불가") and len(fake.calls) == n


def test_suggestion_without_cited_facts_is_labelled(w, fake):
    fake.answer, fake.general = "", "- 서명 실패 시 재시도 안내"
    sid = w["dev"].post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "예외 처리를 제안해 줘"}).json()["session_id"]
    m = w["dev"].get(f"/api/chat/sessions/{sid}").json()["messages"][-1]
    assert m["content"].startswith("기록으로 바로 확인되는 내용은 없습니다") and m["general_knowledge"] == "- 서명 실패 시 재시도 안내" and m["insufficient"]
