"""PHASE I: email agent — contacts, report / project-status mail, attachments, approval, history (real local SMTP)."""

import io
from datetime import date

import docx
import pytest
from pypdf import PdfReader
from sqlalchemy import select

from app.ai import registry
from app.config import get_settings
from app.models import AuditLog, Job, Meeting, OutboundEmail, Report
from app.services import llm_service, storage
from app.services.llm_service import CallStats
from app.services.report import service as rservice
from tests.history_eval import seed
from tests.test_email import smtp  # noqa: F401 - fixture: aiosmtpd on localhost
from tests.test_knowledge import make_docx, run_jobs as run_index_jobs

STATS = CallStats(model="fake", seconds=0.1, load_seconds=0, prompt_tokens=1, output_tokens=1, tokens_per_second=1)
SECTIONS = [{"key": "summary", "title": "주요 진행 사항", "body": "- CheckMATE 오류 재검증 진행 중 [S1]\n- 근거 없는 문장임 (근거 없음)"},
            {"key": "done", "title": "완료 업무", "body": "- 일정표 업데이트 완료 [S2]"}]


@pytest.fixture
def data(db):
    return seed(db)


def final_report(db, project, status="FINAL") -> Report:
    r = Report(kind="WEEKLY", title="주간업무보고 — 방카", project_id=project.id, period_start=date(2026, 11, 16), period_end=date(2026, 11, 22),
               generation="READY", created_by="tester")
    db.add(r)
    db.commit()
    src = [{"ref": "S1", "kind": "TASK", "project_id": project.id, "project_name": project.name, "title": "업무: 재검증", "text": "상태 진행 중", "date": "2026-10-27",
            "link": {}, "cited": True}]
    rservice.add_version(db, r, {"sections": SECTIONS, "tables": [{"title": "진행 중·예정 업무", "columns": ["업무", "담당"], "rows": [["재검증", "이지은"]]}],
                                 "facts": ["보고서 종류: 주간업무보고"]}, src, None, "AI", "ai", note=None)
    if status == "FINAL":
        rservice.finalize(db, r)
    return r


def compose(**kw) -> dict:
    return {"to": ["lead@example.com"], "cc": [], "attachments": []} | kw


def preview(client, body):
    return client.post("/api/outbound/preview", json=body)


def send(client, req, pv, **kw):
    return client.post("/api/outbound/send", json=req | {"subject": pv["subject"], "body": pv["body"], "content_hash": pv["content_hash"], "confirm": True} | kw)


# ---- contacts --------------------------------------------------------------------------------------


def test_contacts_crud_and_validation(client, db, data):
    a = data["A"]
    r = client.post("/api/contacts", json={"name": "이지은", "email": "JiEun@Example.com", "organization": "품질팀", "project_id": a.id})
    assert r.status_code == 201 and r.json()["email"] == "jieun@example.com" and r.json()["project_name"] == a.name
    assert client.post("/api/contacts", json={"name": "중복", "email": "jieun@example.com"}).status_code == 409
    assert client.post("/api/contacts", json={"name": "잘못", "email": "not-an-email"}).status_code == 422
    assert client.post("/api/contacts", json={"name": "a\r\nBcc: x@y.z", "email": "ok@example.com"}).status_code == 422
    client.post("/api/contacts", json={"name": "김민수", "email": "minsu@example.com"})
    assert [c["name"] for c in client.get("/api/contacts", params={"q": "품질"}).json()] == ["이지은"]
    assert [c["name"] for c in client.get("/api/contacts", params={"project": a.id}).json()] == ["이지은"]
    cid = r.json()["id"]
    assert client.put(f"/api/contacts/{cid}", json={"name": "이지은 대리", "email": "minsu@example.com"}).status_code == 409
    assert client.put(f"/api/contacts/{cid}", json={"name": "이지은 대리", "email": "jieun@example.com"}).json()["name"] == "이지은 대리"
    assert client.delete(f"/api/contacts/{cid}").status_code == 204
    assert db.scalar(select(AuditLog).where(AuditLog.target_type == "contact", AuditLog.action == "DELETE"))


# ---- report mail ----------------------------------------------------------------------------------------


def test_only_final_reports_can_be_mailed(client, db, data, smtp):
    r = final_report(db, data["A"], status="DRAFT")
    body = compose(kind="REPORT", report_id=r.id)
    assert client.post("/api/outbound/draft", json={"kind": "REPORT", "report_id": r.id}).status_code == 409
    assert preview(client, body).status_code == 409


def test_report_mail_preview_approval_and_delivery(client, db, data, smtp):
    a = data["A"]
    r = final_report(db, a)
    d = client.post("/api/outbound/draft", json={"kind": "REPORT", "report_id": r.id}).json()
    assert d["subject"] == "[주간업무보고] 주간업무보고 — 방카" and "■ 주요 진행 사항" in d["body"]
    assert "[S1]" not in d["body"] and "(근거 없음)" not in d["body"]  # citations belong to the attached report, not the mail text
    keys = [x["key"] for x in d["attachments"]]
    assert keys == [f"report:{r.id}:pdf", f"report:{r.id}:docx"] and d["smtp_ready"]

    body = compose(kind="REPORT", report_id=r.id, attachments=keys)
    pv = preview(client, body).json()
    assert len(pv["content_hash"]) == 64 and [x["name"] for x in pv["attachments"]] == ["주간업무보고 — 방카 v1.pdf", "주간업무보고 — 방카 v1.docx"]
    assert any("연락처에 없는 주소" in w for w in pv["warnings"])
    assert smtp.messages == [] and db.scalar(select(OutboundEmail.id)) is None  # preview sends and records nothing

    assert send(client, body, pv, confirm=False).status_code == 400
    assert send(client, body, pv, content_hash="0" * 64).status_code == 409
    assert send(client, body, pv, body=pv["body"] + "\n추가").status_code == 409  # text changed after preview
    assert send(client, body | {"attachments": keys[:1]}, pv).status_code == 409  # attachment choice changed
    assert smtp.messages == []

    ok = send(client, body, pv)
    assert ok.status_code == 200 and ok.json()["status"] == "SENT" and ok.json()["kind"] == "REPORT"
    (rcpts, msg), = smtp.messages
    assert rcpts == ["lead@example.com"] and msg["Subject"] == "[주간업무보고] 주간업무보고 — 방카"
    parts = {p.get_filename(): p.get_content() for p in msg.iter_attachments()}
    assert set(parts) == {"주간업무보고 — 방카 v1.pdf", "주간업무보고 — 방카 v1.docx"}
    assert "주요 진행 사항" in PdfReader(io.BytesIO(parts["주간업무보고 — 방카 v1.pdf"])).pages[0].extract_text()
    assert any("주요 진행 사항" in p.text for p in docx.Document(io.BytesIO(parts["주간업무보고 — 방카 v1.docx"])).paragraphs)
    rec = db.scalar(select(OutboundEmail))
    assert rec.report_version == 1 and rec.sent_by == "tester" and [x["name"] for x in rec.attachments] == list(parts)
    audit = db.scalar(select(AuditLog).where(AuditLog.action == "SEND", AuditLog.target_id == r.id))
    assert audit.detail["kind"] == "REPORT" and audit.detail["report_version"] == 1


def test_report_changed_after_preview_blocks_send(client, db, data, smtp):
    r = final_report(db, data["A"])
    body = compose(kind="REPORT", report_id=r.id, attachments=[f"report:{r.id}:pdf"])
    d = client.post("/api/outbound/draft", json={"kind": "REPORT", "report_id": r.id}).json()
    pv = preview(client, body | {"subject": d["subject"], "body": d["body"]}).json()
    rservice.reopen(db, r)
    v = rservice.version(db, r)
    rservice.edit(db, r, sections=[dict(s) | {"body": s["body"] + "\n- 추가함"} for s in v.content["sections"]], title=None, note=None, base_version=1, by="tester")
    rservice.finalize(db, r)
    assert send(client, body | {"subject": d["subject"], "body": d["body"]}, pv).status_code == 409  # attached report is now v2
    assert smtp.messages == []


# ---- project-status mail ---------------------------------------------------------------------------------


def test_project_status_mail_with_document_attachment(client, db, data, smtp):
    a = data["A"]
    client.post("/api/contacts", json={"name": "팀장", "email": "lead@example.com", "project_id": a.id})
    up = client.post(f"/api/projects/{a.id}/documents", files={"file": ("규칙.docx", io.BytesIO(make_docx()), "application/octet-stream")})
    run_index_jobs()
    doc_id = up.json()["id"]
    d = client.post("/api/outbound/draft", json={"kind": "PROJECT_STATUS", "project_id": a.id}).json()
    assert d["subject"].startswith(f"[진행 현황] {a.name}") and "■ 진행 중 업무" in d["body"]
    assert "CheckMATE 오류 재검증 — 담당 이지은 / 진행 중" in d["body"] and "대상 상품 목록 정리" not in d["body"]  # DONE task not listed
    assert "B 업무" not in d["body"]  # other project
    assert [c["email"] for c in d["suggested"]] == ["lead@example.com"] and f"document:{doc_id}" in [x["key"] for x in d["attachments"]]
    body = compose(kind="PROJECT_STATUS", project_id=a.id, attachments=[f"document:{doc_id}"], cc=["Lead@example.com", "pm@example.com"])
    pv = preview(client, body).json()
    assert pv["cc"] == ["pm@example.com"]  # a cc that is already a recipient is dropped
    assert send(client, body, pv).json()["status"] == "SENT"
    (_, msg), = smtp.messages
    att = next(msg.iter_attachments())
    from app.models import KnowledgeDocument

    stored = storage.resolve(db.get(KnowledgeDocument, doc_id).stored_path).read_bytes()
    assert att.get_filename() == "규칙.docx" and att.get_content() == stored


def test_tampered_attachment_and_size_limit(client, db, data, smtp, monkeypatch):
    a = data["A"]
    up = client.post(f"/api/projects/{a.id}/documents", files={"file": ("규칙.docx", io.BytesIO(make_docx()), "application/octet-stream")}).json()
    body = compose(kind="PROJECT_STATUS", project_id=a.id, attachments=[f"document:{up['id']}"])
    pv = preview(client, body).json()
    from app.models import KnowledgeDocument

    storage.resolve(db.get(KnowledgeDocument, up["id"]).stored_path).write_bytes(b"PK\x03\x04 changed on disk")
    r = send(client, body, pv)
    assert r.status_code == 409 and "바뀌었습니다" in r.json()["detail"] and smtp.messages == []
    monkeypatch.setattr(get_settings(), "email_max_attachment_mb", 0.00001)
    assert preview(client, body).status_code == 422


def test_body_with_citations_is_flagged(client, db, data, smtp):
    pv = preview(client, compose(kind="PROJECT_STATUS", project_id=data["A"].id, subject="현황", body="재검증 진행 중 [S3]")).json()
    assert any("근거 표시" in w for w in pv["warnings"])


def test_smtp_failure_and_missing_configuration(client, db, data, smtp, monkeypatch):
    body = compose(kind="PROJECT_STATUS", project_id=data["A"].id)
    pv = preview(client, body).json()
    monkeypatch.setattr(get_settings(), "smtp_port", 1)  # nothing listens there
    r = send(client, body, pv)
    assert r.status_code == 502 and db.scalar(select(OutboundEmail.status)) == "FAILED"
    monkeypatch.setattr(get_settings(), "smtp_host", "")
    assert send(client, body, pv).status_code == 409


# ---- AI summary -----------------------------------------------------------------------------------------------


class FakeSummary:
    name = "fake"

    def __init__(self, text="재검증이 진행 중이며 12월 31일까지 완료 예정입니다.", error=None):
        self.text, self.error, self.calls = text, error, []

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append(user)
        if self.error:
            raise self.error
        return schema(summary=self.text), STATS

    def installed_models(self):
        return []

    def unload_all(self):
        return []


def test_ai_summary_is_checked_and_never_sends(client, db, data, smtp):
    f = FakeSummary()
    registry.use_llm(f)
    try:
        r = client.post("/api/outbound/summary", json={"kind": "PROJECT_STATUS", "project_id": data["A"].id})
        assert r.status_code == 200 and r.json()["summary"].startswith("재검증")
        assert any("12월 31일" in n for n in r.json()["notes"])  # not in the source text
        assert "<mail_source>" in f.calls[0] and "B 업무" not in f.calls[0]
        assert "안녕하세요" not in f.calls[0] and "감사합니다" not in f.calls[0] and "공유드립니다" not in f.calls[0]  # substance only
        assert smtp.messages == [] and db.scalar(select(OutboundEmail.id)) is None
        f.error = llm_service.LLMError("Ollama에 연결할 수 없습니다")
        assert client.post("/api/outbound/summary", json={"kind": "PROJECT_STATUS", "project_id": data["A"].id}).status_code == 503
        f.error = None
        m = db.scalar(select(Meeting).where(Meeting.project_id == data["A"].id))
        db.add(Job(meeting_id=m.id, status="ANALYZING"))
        db.commit()
        assert client.post("/api/outbound/summary", json={"kind": "PROJECT_STATUS", "project_id": data["A"].id}).status_code == 409
    finally:
        registry._llm = None  # noqa: SLF001


# ---- history ------------------------------------------------------------------------------------------------------


def test_history_merges_meeting_and_other_mail(client, db, data, smtp):
    from tests.test_minutes import MINUTES
    from tests.conftest import make_meeting

    m = make_meeting(client, title="방카 테스트 회의")
    client.put(f"/api/meetings/{m['id']}/minutes", json=MINUTES)
    mp = client.post(f"/api/meetings/{m['id']}/email/preview", json={"to": ["team@example.com"], "attach_docx": False}).json()
    client.post(f"/api/meetings/{m['id']}/email/send", json={"to": mp["to"], "cc": [], "subject": mp["subject"], "body": mp["body"], "attach_docx": False,
                                                             "content_hash": mp["content_hash"], "confirm": True})
    body = compose(kind="PROJECT_STATUS", project_id=data["A"].id)
    send(client, body, preview(client, body).json())
    rows = client.get("/api/emails/history").json()
    assert [r["kind"] for r in rows] == ["PROJECT_STATUS", "MINUTES"] and rows[1]["source_title"] == "방카 테스트 회의"
    assert [r["kind"] for r in client.get("/api/emails/history", params={"kind": "MINUTES"}).json()] == ["MINUTES"]
    assert [r["kind"] for r in client.get("/api/emails/history", params={"project": data["A"].id}).json()] == ["PROJECT_STATUS"]


def test_requires_login(anon):
    assert anon.get("/api/contacts").status_code == 401
    assert anon.post("/api/outbound/preview", json={"kind": "PROJECT_STATUS"}).status_code == 401
    assert anon.get("/api/emails/history").status_code == 401
