"""PI-2: meeting briefing — record sections (exact, cited), AI questions/agenda (verified), scope, reuse."""

import io
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select

from app.ai import registry
from app.db.session import SessionLocal
from app.models import ActionItem, ActionItemHistory, AuditLog, Meeting, MeetingBriefing, MeetingMinutes, Project
from app.services import background_jobs, llm_service
from app.services.llm_service import CallStats
from tests.history_eval import seed
from tests.test_knowledge import make_docx, run_jobs as run_index

STATS = CallStats(model="fake", seconds=0.1, load_seconds=0, prompt_tokens=1, output_tokens=1, tokens_per_second=1)
SCHED = "2026-12-01"


class FakeBriefLLM:
    name = "fake"

    def __init__(self):
        self.calls: list[str] = []
        self.error = None
        self.make = lambda user: {"questions": [{"text": "재검증 결과가 나왔는지 확인", "refs": ["S1"]}], "agenda": [{"text": "재검증 결과 점검", "refs": ["S1"]}]}

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append(user)
        if self.error:
            raise self.error
        return schema.model_validate(self.make(user)), STATS

    def installed_models(self):
        return []

    def unload_all(self):
        return []


@pytest.fixture
def fake():
    f = FakeBriefLLM()
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


@pytest.fixture
def data(db):
    d = seed(db)
    m8 = d["M"]["M8"]
    mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == m8.id))
    mn.next_meeting_checks = ["수행봇 스케줄 확정 여부"]
    t = db.scalar(select(ActionItem).where(ActionItem.task == "약관 원본 텍스트 수급"))
    t.due_date = date(2026, 11, 28)  # overdue on 12-01
    db.add(ActionItemHistory(action_item_id=t.id, project_id=d["A"].id, field="due_date", old_value="2026-11-20", new_value="2026-11-28", changed_by="tester",
                             source="TASKS_SCREEN", created_at=datetime(2026, 11, 21, 1, tzinfo=UTC)))
    db.add(ActionItemHistory(action_item_id=t.id, project_id=d["A"].id, field="due_date", old_value="2026-11-28", new_value="2026-12-20", changed_by="tester",
                             source="TASKS_SCREEN", created_at=datetime(2026, 12, 5, 1, tzinfo=UTC)))  # after the briefing date
    db.commit()
    return d


def make(client, project_id, **kw):
    r = client.post(f"/api/projects/{project_id}/briefings", json={"scheduled_date": SCHED, "agenda": ["CheckMATE 오류 재검증 결과"]} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def run_jobs():
    with SessionLocal() as s:
        while (j := background_jobs.claim_next(s, "t")) is not None:
            background_jobs.run(s, j)


def items(b, key):
    return b["content"]["sections"][key]["items"]


def test_new_project_without_history(client, db, fake):
    p = Project(project_code="NEW", name="신규")
    db.add(p)
    db.commit()
    b = make(client, p.id)
    assert b["status"] == "READY" and b["sources"] == [] and all(not s["items"] for s in b["content"]["sections"].values())
    assert "과거 기록이 없어" in b["notes"][0] and not fake.calls
    assert db.scalar(select(func.count()).select_from(background_jobs.BackgroundJob)) == 0


def test_record_sections_are_exact_scoped_and_cited(client, db, data, fake):
    a, b_ = data["A"], data["B"]
    b = make(client, a.id)
    assert b["status"] == "PENDING"
    recent = [i["text"] for i in items(b, "recent_meetings")]
    assert recent[0].startswith("2026-11-24 RPA 연계 회의") and len(recent) == 3
    assert not any("향후 CheckMATE" in t for t in recent)  # 12-08 is after the briefing date
    open_t = [i["text"] for i in items(b, "open_tasks")]
    assert open_t[0].startswith("CheckMATE 오류 재검증")  # agenda-related first
    assert not any("대상 상품 목록" in t or "미래 업무" in t or "B 업무" in t for t in open_t)
    over = [i["text"] for i in items(b, "overdue_tasks")]
    assert len(over) == 1 and over[0].startswith("약관 원본 텍스트 수급") and "2026-11-28" in over[0]
    assert any("2026-11-20 → 2026-11-28" in i["text"] for i in items(b, "schedule_changes"))
    assert not any("2026-12-20" in i["text"] for i in items(b, "schedule_changes"))
    qs = [i["text"] for i in items(b, "record_questions")]
    assert any("수행봇 스케줄 확정 여부" in q for q in qs) and any("약관 원본 텍스트 수급" in q for q in qs)
    # every item points at an existing source of project A
    refs = {s["ref"]: s for s in b["sources"]}
    a_meetings = {m.id for m in db.scalars(select(Meeting).where(Meeting.project_id == a.id))}
    for sec in b["content"]["sections"].values():
        for it in sec["items"]:
            assert it["refs"] and all(r in refs for r in it["refs"])
    assert all(s["link"].get("meeting_id") in a_meetings for s in b["sources"] if s["link"].get("meeting_id"))
    assert not any("B 업무" in s["text"] or "변액" in s["title"] for s in b["sources"])
    assert b_.id != a.id


def test_ai_part_keeps_only_verified_items(client, db, data, fake):
    def answer(user):
        assert user.count("</project_records>") == 1
        return {"questions": [{"text": "재검증 결과는?", "refs": ["S1", "S99"]}, {"text": "근거 없는 질문", "refs": []},
                              {"text": "12월 31일까지 끝나나요?", "refs": ["S1"]}],
                "agenda": [{"text": "약관 수급 일정 재확인", "refs": ["S2"]}]}

    fake.make = answer
    b = make(client, data["A"].id)
    run_jobs()
    d = client.get(f"/api/briefings/{b['id']}").json()
    assert d["status"] == "READY"
    assert d["content"]["ai"]["questions"] == [{"text": "재검증 결과는?", "refs": ["S1"]}]
    assert d["content"]["ai"]["agenda"] == [{"text": "약관 수급 일정 재확인", "refs": ["S2"]}]
    assert any("근거 번호" in n for n in d["notes"]) and any("날짜" in n for n in d["notes"])


def test_llm_failure_keeps_the_record_sections(client, db, data, fake):
    fake.error = llm_service.LLMError("Ollama에 연결할 수 없습니다")
    b = make(client, data["A"].id)
    run_jobs()
    d = client.get(f"/api/briefings/{b['id']}").json()
    assert d["status"] == "READY" and d["content"]["ai"] == {"questions": [], "agenda": []} and items(d, "open_tasks")
    assert "Ollama" in d["notes"][0]


def test_reuse_and_staleness(client, db, data, fake):
    a = data["A"]
    b1 = make(client, a.id)
    run_jobs()
    again = make(client, a.id)
    assert again["id"] == b1["id"] and again["reused"] and len(fake.calls) == 1  # same inputs + same records → no new AI call
    other = make(client, a.id, agenda=["보고서 양식"])
    assert other["id"] != b1["id"]
    assert make(client, a.id)["id"] == b1["id"]  # still found after a briefing with other inputs
    t = db.scalar(select(ActionItem).where(ActionItem.task == "보고서 템플릿 작성"))
    t.status = "DONE"
    db.commit()
    assert client.get(f"/api/briefings/{b1['id']}").json()["stale"]  # records changed since
    assert make(client, a.id)["id"] != b1["id"]  # same inputs, changed records → not reused
    nb = client.post(f"/api/briefings/{b1['id']}/regenerate").json()
    assert nb["id"] != b1["id"] and client.get(f"/api/briefings/{b1['id']}").status_code == 200  # earlier one kept


def test_meeting_being_prepared_is_not_its_own_source(client, db, data, fake):
    m8 = data["M"]["M8"]
    b = make(client, data["A"].id, meeting_id=m8.id, scheduled_date=None)
    assert b["scheduled_date"] == "2026-11-24" and all(s["link"].get("meeting_id") != m8.id for s in b["sources"])
    assert client.get(f"/api/meetings/{m8.id}/briefing").json()["id"] == b["id"]
    later = make(client, data["A"].id, meeting_id=m8.id)  # date given explicitly, after the meeting itself
    assert all(s["link"].get("meeting_id") != m8.id for s in later["sources"])
    bm = data["M"]["M1"]
    assert client.post(f"/api/projects/{data['B'].id}/briefings", json={"meeting_id": bm.id}).status_code == 422  # meeting of another project


def test_selected_documents(client, db, data, fake):
    a, bp = data["A"], data["B"]
    da = client.post(f"/api/projects/{a.id}/documents", files={"file": ("규칙.docx", io.BytesIO(make_docx()), "application/octet-stream")}).json()
    db_ = client.post(f"/api/projects/{bp.id}/documents", files={"file": ("B.docx", io.BytesIO(make_docx(["B 문서"])), "application/octet-stream")}).json()
    run_index()
    b = make(client, a.id, document_ids=[da["id"]], agenda=["반올림 규칙"])
    docs = items(b, "related_documents")
    assert docs and docs[0]["tag"] == "선택한 문서" and docs[0]["text"].startswith("규칙")
    assert client.post(f"/api/projects/{a.id}/briefings", json={"document_ids": [db_["id"]]}).status_code == 422


def test_listing_delete_and_auth(client, anon, db, data, fake):
    a = data["A"]
    b = make(client, a.id)
    assert [x["id"] for x in client.get(f"/api/projects/{a.id}/briefings").json()] == [b["id"]]
    assert client.delete(f"/api/briefings/{b['id']}").status_code == 204
    assert db.scalar(select(func.count()).select_from(MeetingBriefing)) == 0
    assert {x.action for x in db.scalars(select(AuditLog).where(AuditLog.target_type == "briefing"))} == {"BRIEFING_CREATE", "DELETE"}
    assert anon.get(f"/api/projects/{a.id}/briefings").status_code == 401
    assert client.post(f"/api/projects/{'0' * 32}/briefings", json={}).status_code == 404


def test_documents_of_another_project_never_reach_the_sections(client, db, data, fake):
    from app.intelligence import briefing as svc
    bp = data["B"]
    other = client.post(f"/api/projects/{bp.id}/documents", files={"file": ("B.docx", io.BytesIO(make_docx(["B 문서"])), "application/octet-stream")}).json()
    run_index()
    fake_b = MeetingBriefing(project_id=data["A"].id, scheduled_date=date(2026, 12, 1), agenda=[], attendees=[], document_ids=[other["id"]])
    sections, sources, _ = svc.build_sections(db, fake_b)
    assert not sections["related_documents"]["items"] and all(s["link"].get("document_id") != other["id"] for s in sources)
