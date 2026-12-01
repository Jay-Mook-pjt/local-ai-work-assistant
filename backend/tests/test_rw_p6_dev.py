"""Role-based workspace PHASE 6: technical environment, knowledge category / verification, AI development support."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy import text as sa_text

from app.ai import registry
from app.core import access
from app.models import AuditLog, ChatMessage, Defect, EntityHistory, KnowledgeChunk, KnowledgeDocument, WbsItem
from app.services import dev_assist
from app.services.knowledge.index import terms
from tests.test_chat import FakeChatLLM
from tests.test_si_access import uid, user_client

ALL = frozenset(access.PROJECT_ROLES)


def _doc(db, pid, title, text, uploaded_by="pl", **kw):
    d = KnowledgeDocument(project_id=pid, title=title, original_filename=f"{title}.txt", stored_path=f"x/{title}.txt", file_type="txt", mime_type="text/plain",
                          size_bytes=10, sha256=title.encode().hex()[:64].ljust(64, "0"), text_status="EXTRACTED", chunk_count=1, uploaded_by=uploaded_by, **kw)
    db.add(d)
    db.flush()
    t, n = terms(text)
    c = KnowledgeChunk(document_id=d.id, project_id=pid, position=0, text=text, token_count=n)
    db.add(c)
    db.flush()
    db.execute(sa_text("INSERT INTO chunks_fts (terms, chunk_id, project_id, source_kind) VALUES (:t, :c, :p, 'KNOWLEDGE')"), {"t": t, "c": c.id, "p": pid})
    return d


@pytest.fixture
def w(client, db):
    ids = {k: client.post("/api/projects", json={"name": f"{k} 개발", "project_code": f"DV{k}"}).json()["id"] for k in "AB"}
    cs = {n: user_client(db, n) for n in ("pm", "pl", "dev", "out")}
    A, B = ids["A"], ids["B"]
    for n, role in (("pm", "PM"), ("pl", "PL"), ("dev", "DEVELOPER")):
        assert client.post(f"/api/projects/{A}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    doc = _doc(db, A, "결제 장애 사례", "PaymentTimeoutException 발생 시 PG 연결 시간 초과. 조치: 타임아웃 5초로 늘리고 재시도 1회.")
    doc_b = _doc(db, B, "B 결제 장애", "PaymentTimeoutException B 프로젝트 비밀 조치", uploaded_by="tester")
    df = Defect(project_id=A, df_no=1, df_code="DF-001", title="결제 PaymentTimeoutException", description="결제 승인 중 시간 초과", status="CLOSED",
                resolution="커넥션 풀 크기 조정", created_by="pl")
    wb = WbsItem(project_id=A, title="결제 API", assignee_user_id=uid(db, "dev"), status="IN_PROGRESS")
    db.add_all([df, wb])
    db.commit()
    return {**ids, **cs, "doc": doc.id, "doc_b": doc_b.id, "defect": df.id, "wbs": wb.id}


@pytest.fixture
def fake():
    f = FakeChatLLM(answer="이 프로젝트는 Java 17을 씁니다 [S1].", general="- 원인 후보: PG 연결 타임아웃\n- 확인: 커넥션 풀")
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


ENV = {"language": "Java", "version": "17", "framework": "Spring Boot 3", "database": "PostgreSQL 16", "conventions": "서비스 계층에서만 트랜잭션",
       "approved_libraries": ["Lombok", "lombok", " MapStruct ", ""]}


# ---- technical environment -----------------------------------------------------------------------------------------------------


def test_tech_env_is_read_by_members_and_edited_by_pm_pl(db, w):
    A = w["A"]
    empty = w["dev"].get(f"/api/projects/{A}/tech-env").json()
    assert empty["empty"] and empty["can_edit"] is False and empty["approved_libraries"] == []
    assert w["dev"].put(f"/api/projects/{A}/tech-env", json=ENV).status_code == 403
    assert w["out"].get(f"/api/projects/{A}/tech-env").status_code in (403, 404)
    r = w["pl"].put(f"/api/projects/{A}/tech-env", json=ENV)
    assert r.status_code == 200, r.text
    assert r.json()["approved_libraries"] == ["Lombok", "MapStruct"] and r.json()["updated_by"] == "pl" and not r.json()["empty"]
    assert w["pl"].put(f"/api/projects/{A}/tech-env", json={"language": "x" * 101}).status_code == 422
    assert w["pm"].put(f"/api/projects/{A}/tech-env", json={"version": "21"}).json()["language"] == "Java"  # partial update keeps the rest
    hist = {(h.field, h.new_value) for h in db.scalars(select(EntityHistory).where(EntityHistory.target_type == "TECH_ENV"))}
    assert ("language", "Java") in hist and ("version", "21") in hist and ("approved_libraries", "Lombok, MapStruct") in hist


# ---- knowledge category and verification ---------------------------------------------------------------------------------------


def test_category_and_verification(client, db, w):
    doc = w["doc"]
    assert w["dev"].patch(f"/api/knowledge-documents/{doc}", json={"category": "INCIDENT"}).json()["category"] == "INCIDENT"
    assert w["dev"].patch(f"/api/knowledge-documents/{doc}", json={"category": "NOPE"}).status_code == 422
    assert w["dev"].post(f"/api/knowledge-documents/{doc}/verify", json={"verified": True}).status_code == 403  # not PM / PL
    r = w["pl"].post(f"/api/knowledge-documents/{doc}/verify", json={"verified": True})
    assert r.status_code == 403 and "올린 사람" in r.json()["detail"]  # pl uploaded it
    assert w["out"].post(f"/api/knowledge-documents/{doc}/verify", json={"verified": True}).status_code in (403, 404)
    listed = {d["id"]: d for d in w["pm"].get("/api/knowledge-documents").json()}
    assert listed[doc]["can_verify"] is True and w["pl"].get("/api/knowledge-documents").json()[0]["can_verify"] is False
    r = w["pm"].post(f"/api/knowledge-documents/{doc}/verify", json={"verified": True})
    assert r.status_code == 200 and r.json()["verified_by"] == "pm" and r.json()["verified_at"]
    assert [d["id"] for d in w["pm"].get("/api/knowledge-documents", params={"verified": True}).json()] == [doc]
    assert [d["id"] for d in w["pm"].get("/api/knowledge-documents", params={"category": "INCIDENT"}).json()] == [doc]
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "KNOWLEDGE_VERIFY")) is not None
    # moving the document to another project takes the verification away
    assert client.patch(f"/api/knowledge-documents/{doc}", json={"project_id": w["B"]}).json()["verified_at"] is None
    assert client.patch(f"/api/knowledge-documents/{doc}", json={"project_id": w["A"]}).status_code == 200
    assert w["pm"].post(f"/api/knowledge-documents/{doc}/verify", json={"verified": False}).json()["verified_at"] is None


# ---- development support -------------------------------------------------------------------------------------------------------------


def _ask(c, w, **kw):
    return c.post("/api/dev/assist", json={"project_id": w["A"], **kw})


def test_error_log_analysis_uses_env_defects_and_documents_of_the_project(db, w, fake):
    assert w["pl"].put(f"/api/projects/{w['A']}/tech-env", json=ENV).status_code == 200
    r = _ask(w["dev"], w, mode="ERROR_LOG", request="결제 승인 오류 원인", material="ERROR PaymentTimeoutException at <PgClient>\npassword=abc123 token: xyz")
    assert r.status_code == 202, r.text
    assert r.json()["masked"] == 2
    s = w["dev"].get(f"/api/chat/sessions/{r.json()['session_id']}").json()
    q, a = s["messages"]
    assert "abc123" not in q["content"] and "xyz" not in q["content"] and "password=***" in q["content"]  # secrets never stored
    assert a["status"] == "DONE" and a["mode"] == "AI" and a["intent"] == "ERROR_LOG" and a["general_knowledge"].startswith("- 원인 후보")
    kinds = [x["kind"] for x in a["sources"]]
    assert kinds[0] == "TECH_ENV" and "DEFECT" in kinds and "DOCUMENT" in kinds and a["sources"][0]["cited"]
    assert not any("B 결제" in x["title"] or "비밀" in x["text"] for x in a["sources"])  # project B never
    call = fake.calls[-1]
    assert "abc123" not in call["user"]  # nor sent to the model
    assert "개발 지원 AI" in call["system"] and "<material>" in call["user"] and "‹PgClient›" in call["user"] and "Java" in call["user"]
    assert s["context_type"] == "DEV"


def test_verified_knowledge_comes_first(db, w):
    from app.models import Project
    from app.services.chat.retrieval import Source

    _doc(db, w["A"], "일반 메모", "PaymentTimeoutException 발생 시 PG 연결 시간 초과. 메모: 아직 원인 모름, 재시도 검토.")  # about as relevant
    pr = db.get(Project, w["A"])
    before = [s.title for _, s, _ in dev_assist._doc_hits(db, pr, "PaymentTimeoutException", 5, Source)]  # noqa: SLF001
    db.get(KnowledgeDocument, w["doc"]).verified_at = db.get(KnowledgeDocument, w["doc"]).uploaded_at
    db.commit()
    after = [s.title for _, s, _ in dev_assist._doc_hits(db, pr, "PaymentTimeoutException", 5, Source)]  # noqa: SLF001
    assert before[0].startswith("문서: 일반 메모") and "검증된 지식" in after[0] and set(before) == {t.replace(" · 검증된 지식", "") for t in after}


def test_similar_search_needs_no_llm(w, fake):
    n = len(fake.calls)
    r = _ask(w["dev"], w, mode="SIMILAR", request="PaymentTimeoutException 결제")
    a = w["dev"].get(f"/api/chat/sessions/{r.json()['session_id']}").json()["messages"][1]
    assert a["mode"] == "RECORDS" and len(fake.calls) == n
    assert a["sources"][0]["kind"] == "DEFECT" and "해결됨" in a["sources"][0]["title"]
    none = _ask(w["dev"], w, mode="SIMILAR", request="전혀관계없는단어조합")
    assert w["dev"].get(f"/api/chat/sessions/{none.json()['session_id']}").json()["messages"][1]["mode"] == "RULE"


def test_dev_assist_rules(client, db, w, fake, monkeypatch):
    assert _ask(w["out"], w, mode="CODE_DRAFT", request="x").status_code == 404
    assert _ask(w["dev"], w, mode="CODE_REVIEW", request="봐 줘").status_code == 422  # no code pasted
    assert _ask(w["dev"], w, mode="CODE_DRAFT").status_code == 422  # nothing asked
    assert _ask(w["dev"], w, mode="CODE_DRAFT", request="x" * 2001).status_code == 422
    wb_b = WbsItem(project_id=w["B"], title="B 작업")
    db.add(wb_b)
    db.commit()
    assert _ask(w["dev"], w, mode="TEST_CASES", work_kind="WBS", work_id=wb_b.id).status_code == 404  # dev cannot see B
    assert _ask(client, w, mode="TEST_CASES", work_kind="WBS", work_id=wb_b.id).status_code == 422  # other project than the request
    r = _ask(w["dev"], w, mode="TEST_CASES", work_kind="WBS", work_id=w["wbs"])
    assert r.status_code == 202 and "결제 API" in fake.calls[-1]["user"]  # the work item is part of the context
    sid = r.json()["session_id"]
    assert w["dev"].post(f"/api/chat/sessions/{sid}/messages", json={"content": "더 알려줘"}).status_code == 409  # not through the chat screen
    assert [h["mode"] for h in w["dev"].get("/api/dev/history").json()] == ["TEST_CASES"] and w["pl"].get("/api/dev/history").json() == []
    monkeypatch.setitem(access.PERMISSIONS, "ai.context", frozenset(ALL - {"DEVELOPER"}))
    assert _ask(w["dev"], w, mode="CODE_DRAFT", request="x").status_code == 403
    # nothing was changed by the AI
    assert db.scalar(select(WbsItem.status).where(WbsItem.id == w["wbs"])) == "IN_PROGRESS"
    assert db.scalar(select(ChatMessage.id).where(ChatMessage.status == "PENDING")) is None


def test_work_item_context_includes_the_tech_env(w, fake):
    assert w["pl"].put(f"/api/projects/{w['A']}/tech-env", json=ENV).status_code == 200
    sid = w["dev"].post(f"/api/work/WBS/{w['wbs']}/ai", json={"content": "구현 방법 제안해 줘"}).json()["session_id"]
    srcs = w["dev"].get(f"/api/chat/sessions/{sid}").json()["messages"][1]["sources"]
    assert [x["kind"] for x in srcs[:2]] == ["WORK", "TECH_ENV"]


def test_redact():
    text, n = dev_assist.redact('db.password = "s3cr3t"\nAuthorization: Bearer abc.def\napi_key=K1\n-----BEGIN RSA PRIVATE KEY-----\nAAA\n-----END RSA PRIVATE KEY-----')
    assert n == 4 and "s3cr3t" not in text and "abc.def" not in text and "K1" not in text and "AAA" not in text
    assert dev_assist.redact("결제 timeout 5s")[1] == 0
    code, n = dev_assist.redact("const DB_PASSWORD = 'hunter2'; // password: hunter2\njwtSecret: `abc`\nheaders['x-api-key'] = k9")
    assert n == 4 and "hunter2" not in code and "abc" not in code and "k9" not in code, code
    assert dev_assist.split(dev_assist.compose("ERROR_LOG", "요청", "로그\n줄")) == ("요청", "로그\n줄")


def test_records_cited_in_the_suggestion_are_marked(w, fake):
    assert w["pl"].put(f"/api/projects/{w['A']}/tech-env", json=ENV).status_code == 200
    fake.answer, fake.general = "", "- any 사용은 코딩 규칙 위반입니다 [S1]."
    sid = _ask(w["dev"], w, mode="CODE_REVIEW", request="검토", material="function f(x: any) {}").json()["session_id"]
    a = w["dev"].get(f"/api/chat/sessions/{sid}").json()["messages"][1]
    assert a["content"].startswith("아래 AI 제안은 [S1] 기록을 참고했습니다") and a["sources"][0]["cited"]
