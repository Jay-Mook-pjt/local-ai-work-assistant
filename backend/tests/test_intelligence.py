"""PI-1: Project Intelligence data structure — normalised continuity findings, task mentions,
data fingerprint + cache, project snapshot (ids for every source), project isolation, migration backfill."""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.db.session import engine
from app.intelligence import engine as intel, findings
from app.intelligence.fingerprint import project_fingerprint
from app.models import ActionItem, ContinuityFinding, IntelCache, Meeting, MeetingMinutes, Project, TaskMention
from tests.history_eval import seed
from tests.test_continuity import analyse, llm, world  # noqa: F401 - fixtures + helper

TODAY = date(2026, 11, 25)
SAMPLE = {
    "completed_items": [{"ref": "P1", "meeting_id": "m-old", "source_type": "ACTION_ITEM", "source_record_id": "t1", "text": "약관 수급",
                         "previous_status": "PENDING", "status": "COMPLETED", "evidence": "약관은 받았습니다.", "timestamp": "00:00:10"}],
    "delayed_items": [{"ref": "P2", "meeting_id": "m-old", "source_type": "ACTION_ITEM", "source_record_id": "t2", "text": "스케줄 조정",
                       "previous_status": "PENDING", "status": "DELAYED", "evidence": "다음 달로 미뤘습니다.", "timestamp": "00:00:30"}],
    "stopped_items": [{"ref": "P3", "meeting_id": "m-old", "source_type": "ACTION_ITEM", "source_record_id": "t3", "text": "서버 구매",
                       "previous_status": "PENDING", "status": "CANCELLED", "evidence": "구매는 취소합니다.", "timestamp": "00:00:40"}],
    "unconfirmed_items": [{"ref": "P4", "meeting_id": "m-old", "source_type": "ACTION_ITEM", "source_record_id": "t4", "text": "보고서 양식"}],
    "carried_over_items": [{"ref": "P5", "meeting_id": "m-old", "source_type": "ACTION_ITEM", "source_record_id": "t5", "text": "재검증",
                            "task": "오류 재검증", "assignee": "이지은", "deadline": "금요일", "timestamp": "00:01:00"}],
    "new_items": [{"task": "화면 설계", "assignee": "박정우", "deadline": "미확인", "timestamp": "00:01:10"}],
    "reaffirmed_decisions": [{"ref": "P6", "meeting_id": "m-old", "source_type": "DECISION", "source_record_id": "minutes:x:decision:0",
                              "before": "범위는 3종", "after": "범위는 3종", "change": "REAFFIRMED", "evidence": "3종 그대로", "timestamp": "00:02:00"}],
    "changed_decisions": [{"ref": "P7", "meeting_id": "m-old", "source_type": "PROJECT_DECISION", "source_record_id": "d1", "before": "절사",
                           "after": "사사오입", "change": "CHANGED", "evidence": "사사오입으로 바꾸기로 확정", "timestamp": "00:02:10"}],
    "resolved_issues": [{"ref": "P8", "meeting_id": "m-old", "source_type": "PROJECT_ISSUE", "source_record_id": "i1", "text": "서버 사양", "status": "RESOLVED",
                         "evidence": "증설로 해결", "timestamp": "00:03:00"}],
    "unresolved_issues": [{"ref": "P9", "meeting_id": "m-old", "source_type": "OPEN_ISSUE", "source_record_id": "minutes:x:open_issue:0", "text": "담당자 미정",
                           "status": "UNCONFIRMED", "evidence": "", "timestamp": "미확인"}],
}


# ---- mapping -----------------------------------------------------------------------------------------


def test_mapping_to_the_seven_types():
    from app.services.memory_service import _key

    answers = {_key("TASK_STATUS", "t1|COMPLETED"): "accepted", _key("TASK_STATUS", "t2|DELAYED"): "rejected"}
    rows = map_ = findings.map_continuity(SAMPLE | {"answers": answers}, meeting_id="m-new", project_id="p")
    got = {(r["subject"], r["finding_type"], r["aspect"], r["target_type"], r["review_status"]) for r in map_}
    assert got == {
        ("약관 수급", "COMPLETED", "STATUS", "TASK", "APPLIED"),
        ("스케줄 조정", "DELAYED", "STATUS", "TASK", "REJECTED"),
        ("서버 구매", "CHANGED", "STATUS", "TASK", "PROPOSED"),
        ("보고서 양식", "NEEDS_CONFIRMATION", "STATUS", "TASK", "INFO"),
        ("재검증", "CONTINUED", "MENTION", "TASK", "INFO"),
        ("화면 설계", "NEW", "STATUS", "TASK", "INFO"),
        ("범위는 3종", "CONTINUED", "CONTENT", "DECISION", "INFO"),
        ("절사", "CHANGED", "CONTENT", "DECISION", "PROPOSED"),
        ("서버 사양", "COMPLETED", "STATUS", "ISSUE", "PROPOSED"),
        ("담당자 미정", "NEEDS_CONFIRMATION", "STATUS", "ISSUE", "INFO"),
    }
    changed = next(r for r in rows if r["subject"] == "절사")
    assert (changed["before"], changed["after"], changed["ref_meeting_id"], changed["evidence"]) == ("절사", "사사오입", "m-old", "사사오입으로 바꾸기로 확정")
    assert all(r["meeting_id"] == "m-new" for r in rows) and len({r["finding_key"] for r in rows}) == len(rows)
    assert findings.map_continuity(None, meeting_id="m", project_id=None) == []


# ---- the real flow: analysis → findings → approval states ----------------------------------------------


def test_analysis_fills_findings_and_mentions_and_tracks_approvals(client, media_dir, world, llm, db):  # noqa: F811
    m = analyse(client, media_dir, world["a"].id)
    rows = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == m["id"])))
    by = {(r.subject, r.finding_type) for r in rows}
    assert ("약관 원본 텍스트 수급", "COMPLETED") in by and ("RPA 수행봇 스케줄 조정", "DELAYED") in by
    assert all(r.project_id == world["a"].id for r in rows)
    done = next(r for r in rows if r.finding_type == "COMPLETED" and r.target_type == "TASK")
    assert done.review_status == "PROPOSED" and done.target_ref == world["tasks"]["약관 원본 텍스트 수급"] and done.evidence and done.ref_meeting_id
    # analysis changed no task (approval still needed)
    db.expire_all()
    assert db.get(ActionItem, done.target_ref).status == "PENDING"
    mentions = {(t.action_item_id, t.kind) for t in db.scalars(select(TaskMention).where(TaskMention.meeting_id == m["id"]))}
    assert (done.target_ref, "COMPLETED") in mentions
    assert any(kind == "RAISED" for _, kind in mentions)  # this meeting's own tasks

    url = f"/api/meetings/{m['id']}/memory-proposals"
    props = [p for p in client.get(url).json()["proposals"] if p["kind"] == "TASK_STATUS"]
    accept = next(p for p in props if p["after"] == "COMPLETED")
    reject = next(p for p in props if p["after"] == "DELAYED")
    client.post(url, json={"items": [{"key": accept["key"], "action": "accept"}, {"key": reject["key"], "action": "reject"}]})
    db.expire_all()
    status = {r.subject: r.review_status for r in db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == m["id"], ContinuityFinding.target_type == "TASK"))}
    assert status["약관 원본 텍스트 수급"] == "APPLIED" and status["RPA 수행봇 스케줄 조정"] == "REJECTED"


def test_sync_is_idempotent_and_never_deletes(db, data_meeting):
    m, mn = data_meeting
    findings.sync_meeting(db, m)
    first = {(f.finding_key, f.id) for f in db.scalars(select(ContinuityFinding))}
    mentions = db.scalar(select(func.count()).select_from(TaskMention))
    findings.sync_meeting(db, m)
    assert {(f.finding_key, f.id) for f in db.scalars(select(ContinuityFinding))} == first  # same rows, same ids
    assert db.scalar(select(func.count()).select_from(TaskMention)) == mentions
    cont = dict(mn.continuity)
    cont["delayed_items"] = []
    mn.continuity = cont
    db.commit()
    findings.sync_meeting(db, m)
    rows = list(db.scalars(select(ContinuityFinding)))
    assert len(rows) == len(first)  # nothing deleted
    assert [r.subject for r in rows if not r.active] == ["스케줄 조정"]


@pytest.fixture
def data_meeting(db):
    p = Project(project_code="PI", name="인텔리전스")
    db.add(p)
    db.flush()
    m = Meeting(title="2차", meeting_date=date(2026, 11, 20), project_id=p.id, status="COMPLETED")
    db.add(m)
    db.flush()
    mn = MeetingMinutes(meeting_id=m.id, meeting_summary="요약", discussion_items=[], decisions=[], open_issues=[], next_meeting_checks=[], continuity=SAMPLE)
    db.add(mn)
    db.commit()
    return m, mn


def test_sync_failure_never_breaks_the_caller(db, data_meeting, monkeypatch):
    m, _ = data_meeting
    monkeypatch.setattr(findings, "map_continuity", lambda *a, **k: 1 / 0)
    findings.sync_safely(db, m)  # logged, not raised
    assert db.scalar(select(func.count()).select_from(ContinuityFinding)) == 0


# ---- migration backfill ------------------------------------------------------------------------------------


def _migration():
    path = Path(__file__).parents[1] / "migrations" / "0003_intelligence_backfill.py"
    spec = importlib.util.spec_from_file_location("m0003", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migration_backfills_once_and_leaves_the_json(db, data_meeting):
    m, _ = data_meeting
    db.add(ActionItem(meeting_id=m.id, position=0, task="화면 설계", assignee="박정우", deadline="미확인", status="PENDING", project_id=m.project_id))
    db.commit()
    mod = _migration()
    with engine.begin() as conn:
        mod.upgrade(conn)
    with engine.begin() as conn:
        mod.upgrade(conn)  # second run inserts nothing
    rows = list(db.scalars(select(ContinuityFinding)))
    assert len(rows) == len(findings.map_continuity(SAMPLE, meeting_id=m.id, project_id=m.project_id)) and all(r.origin == "MIGRATED" for r in rows)
    assert db.scalar(select(func.count()).select_from(TaskMention).where(TaskMention.kind == "RAISED")) == 1
    raw = db.execute(text("SELECT continuity FROM meeting_minutes WHERE meeting_id=:m"), {"m": m.id}).scalar()
    assert json.loads(raw) == SAMPLE  # source JSON untouched
    # a later live sync takes the migrated rows over instead of duplicating them
    findings.sync_meeting(db, m)
    assert db.scalar(select(func.count()).select_from(ContinuityFinding)) == len(rows)


# ---- fingerprint, cache, snapshot -----------------------------------------------------------------------


def test_fingerprint_changes_only_with_the_projects_data_or_the_day(db):
    d = seed(db)
    a, b = d["A"], d["B"]
    fa = project_fingerprint(db, a.id, TODAY)
    assert project_fingerprint(db, a.id, TODAY) == fa
    other = db.scalar(select(ActionItem).where(ActionItem.project_id == b.id))
    other.status = "DONE"
    db.commit()
    assert project_fingerprint(db, a.id, TODAY) == fa  # another project's change
    mine = db.scalar(select(ActionItem).where(ActionItem.task == "보고서 템플릿 작성"))
    mine.status = "DONE"
    db.commit()
    fa2 = project_fingerprint(db, a.id, TODAY)
    assert fa2 != fa
    assert project_fingerprint(db, a.id, date(2026, 11, 26)) != fa2  # overdue depends on the day


def test_snapshot_is_cached_until_the_data_changes(db):
    d = seed(db)
    a = d["A"]
    s1, hit1 = intel.snapshot(db, a.id, today=TODAY)
    s2, hit2 = intel.snapshot(db, a.id, today=TODAY)
    assert (hit1, hit2) == (False, True) and s1 == s2
    assert db.scalar(select(IntelCache.hits).where(IntelCache.project_id == a.id)) == 1
    t = db.scalar(select(ActionItem).where(ActionItem.task == "보고서 템플릿 작성"))
    t.status = "DONE"
    db.commit()
    s3, hit3 = intel.snapshot(db, a.id, today=TODAY)
    assert not hit3 and next(x for x in s3["tasks"] if x["id"] == t.id)["closed"]


def test_snapshot_is_scoped_and_every_item_has_its_source(db):
    d = seed(db)
    a, b = d["A"], d["B"]
    s, _ = intel.snapshot(db, a.id, today=TODAY)
    b_meetings = {m.id for m in db.scalars(select(Meeting).where(Meeting.project_id == b.id))}
    assert not {t["meeting_id"] for t in s["tasks"]} & b_meetings and not {m["id"] for m in s["meetings"]} & b_meetings
    assert all(t["id"] and t["meeting_id"] and t["meeting_date"] for t in s["tasks"])
    assert all(x["meeting_id"] for x in s["decisions"] if x["kind"] == "RECORDED")
    assert s["counts"]["open_tasks"] == sum(1 for t in s["tasks"] if not t["closed"])
    future = next(m for m in s["meetings"] if m["title"] == "향후 CheckMATE 오류 회의")
    assert future["upcoming"] and s["latest_meeting_id"] != future["id"]


def test_new_project_without_meetings(db):
    p = Project(project_code="NEW", name="신규")
    db.add(p)
    db.commit()
    s, _ = intel.snapshot(db, p.id, today=TODAY)
    assert s["meetings"] == [] and s["tasks"] == [] and s["latest_meeting_id"] is None and s["counts"]["meetings"] == 0


def test_unknown_project_and_search_scope(db):
    d = seed(db)
    with pytest.raises(intel.IntelError):
        intel.snapshot(db, "0" * 32)
    r = intel.search(db, d["A"].id, "CheckMATE 반올림")
    a_meetings = {m.id for m in db.scalars(select(Meeting).where(Meeting.project_id == d["A"].id))}
    assert r.meetings and {h.unit.meeting.id for h in r.meetings} <= a_meetings
