"""PHASE 8-4: project past-meeting search (tests 3, 4, 5, 6 of the spec)."""

import pytest
from sqlalchemy import select

from app.models import ActionItem, ProjectDecision, ProjectMemory
from app.services import history_search as hs
from tests.conftest import make_meeting
from tests.history_eval import TODAY, evaluate, seed

REF_FIELDS = {"meeting_id", "meeting_title", "meeting_date", "source_type", "source_record_id", "relevance_reason"}


@pytest.fixture
def data(db):
    return seed(db)


def test_tokeniser_strips_particles_and_boilerplate():
    assert hs.words("CheckMATE 오류를 재검증한 결과는 회의에서 확인") == ["checkmate", "오류", "재검증"]
    assert hs.words("서버가 서버를 서버의") == ["서버", "서버", "서버"]
    assert hs.features("재검증") == ["재검", "검증"] and hs.features("rpa") == ["rpa"]


def test_quality_thresholds(db, data):
    """Fixed evaluation set (see tests/history_eval.py). Lexical search; synonyms are a known gap."""
    r = evaluate(db, data)
    assert r["hit@1"] >= 0.9 and r["recall@3"] >= 0.85 and r["mrr"] >= 0.9, r
    assert r["related_precision"] >= 0.8, r
    assert r["no_match_ok"], r
    assert r["decoy_leaks"] == 0 and r["future_leaks"] == 0  # test 3: other project never appears


def test_api_returns_scoped_cited_context(client, db, data):
    """Tests 4–6: same-project search, previous decisions, open action items — each with its source."""
    a, b, M = data["A"], data["B"], data["M"]
    r = client.post(f"/api/projects/{a.id}/history-search", json={"agenda": ["CheckMATE 오류 재검증 결과"], "meeting_date": TODAY.isoformat()})
    assert r.status_code == 200
    ctx = r.json()
    assert ctx["related_meetings"][0]["meeting_id"] == M["M4"].id
    assert "재검증" in ctx["related_meetings"][0]["relevance_reason"]
    b_ids = {m.id for m in db.scalars(select(type(M["M1"])).where(type(M["M1"]).project_id == b.id))}
    every = ctx["related_meetings"] + ctx["evidence"] + ctx["pending_action_items"] + ctx["previous_decisions"] + ctx["related_issues"]
    assert every and not {x["meeting_id"] for x in every} & b_ids
    assert M["FUTURE"].id not in {x["meeting_id"] for x in every}
    for ref in ctx["evidence"] + ctx["pending_action_items"] + ctx["previous_decisions"] + ctx["related_issues"]:
        assert REF_FIELDS <= ref.keys() and all(ref[k] for k in REF_FIELDS)
    # test 6: every open task of project A, none of B, none closed
    pending = {p["text"] for p in ctx["pending_action_items"]}
    assert pending == {"약관 원본 텍스트 수급", "CheckMATE 오류 재검증", "보고서 템플릿 작성", "RPA 수행봇 스케줄 조정"}
    top = ctx["pending_action_items"][0]
    assert top["text"] == "CheckMATE 오류 재검증" and top["status"] == "IN_PROGRESS" and top["assignee"] == "이지은"
    assert db.get(ActionItem, top["source_record_id"]) is not None  # resolvable source
    # test 5: previous decisions with original evidence, the related one first
    dec = ctx["previous_decisions"]
    assert dec[0]["text"] == "금액 반올림 규칙은 원 단위 절사로 통일한다." and dec[0]["source_type"] == "DECISION"
    assert dec[0]["source_record_id"].startswith("minutes:") and dec[0]["evidence"]
    assert len(dec) == 5  # all decisions of the 8 past meetings


def test_transcript_passage_is_cited_with_timestamp(client, data):
    ctx = client.post(f"/api/projects/{data['A'].id}/history-search", json={"agenda": ["금액 끝자리 처리"], "meeting_date": TODAY.isoformat()}).json()
    tr = [e for e in ctx["evidence"] if e["source_type"] == "TRANSCRIPT"]
    assert tr and tr[0]["meeting_id"] == data["M"]["M4"].id and tr[0]["timestamp"] == "00:00:00"
    assert "끝자리" in tr[0]["text"] and tr[0]["source_record_id"].startswith("transcript:")


def test_only_confirmed_project_records_are_used(client, db, data):
    a, M = data["A"], data["M"]
    db.add(ProjectDecision(project_id=a.id, meeting_id=M["M7"].id, decision_content="서버 증설 예산 3천만원 확정", review_status="PROPOSED"))
    db.add(ProjectDecision(project_id=a.id, meeting_id=M["M7"].id, decision_content="서버 증설 보류 유지", review_status="CONFIRMED"))
    db.add(ProjectMemory(project_id=a.id, memory_type="NOTE", memory_content="서버 증설 AI 메모", source_meeting_id=M["M7"].id, review_status="PROPOSED"))
    db.commit()
    ctx = client.post(f"/api/projects/{a.id}/history-search", json={"agenda": ["서버 증설 예산"], "meeting_date": TODAY.isoformat()}).json()
    texts = " ".join(x["text"] for k in ("evidence", "previous_decisions") for x in ctx[k])
    assert "보류 유지" in texts and "3천만원" not in texts and "AI 메모" not in texts
    assert ctx["previous_decisions"][0]["source_type"] == "PROJECT_DECISION"  # confirmed records first


def test_date_window_and_exclusion(client, data):
    a, M = data["A"], data["M"]
    ctx = client.post(f"/api/projects/{a.id}/history-search", json={"agenda": ["CheckMATE"], "meeting_date": "2026-10-31", "date_from": "2026-10-10"}).json()
    ids = {m["meeting_id"] for m in ctx["related_meetings"]}
    assert ids <= {M["M2"].id, M["M3"].id, M["M4"].id} and ctx["searched_meetings"] == 3
    ctx = client.post(f"/api/projects/{a.id}/history-search", json={"agenda": ["CheckMATE 오류"], "exclude_meeting_id": M["M4"].id, "meeting_date": TODAY.isoformat()}).json()
    assert M["M4"].id not in {x["meeting_id"] for x in ctx["related_meetings"] + ctx["evidence"]}


def test_meeting_history_endpoint(client, data):
    a = data["A"]
    m = make_meeting(client, title="CheckMATE 재검증 결과 회의", agenda=["오류 재검증 결과"], meeting_date=TODAY.isoformat(), project_id=a.id)
    ctx = client.get(f"/api/meetings/{m['id']}/history").json()
    assert ctx["related_meetings"][0]["meeting_id"] == data["M"]["M4"].id
    assert m["id"] not in {x["meeting_id"] for x in ctx["related_meetings"]}  # never itself
    free = make_meeting(client)
    assert client.get(f"/api/meetings/{free['id']}/history").json() is None


def test_unknown_project_and_validation(client):
    assert client.post(f"/api/projects/{'0' * 32}/history-search", json={}).status_code == 404
    assert client.post(f"/api/projects/{'0' * 32}/history-search", json={"exclude_meeting_id": "../x"}).status_code == 422
