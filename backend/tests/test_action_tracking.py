"""PI-4: action tracking — assignee / deadline changes become approval proposals (nothing changes before approval,
scenario 9), approval writes the earlier task with history + evidence, the task timeline, repeated-unfinished marks."""

from datetime import date

from sqlalchemy import func, select

from app.intelligence import rules, tracking
from app.models import ActionItem, ActionItemHistory, ContinuityFinding, MeetingRelation
from tests.test_continuity_rules import data, meeting  # noqa: F401 - shared scenario fixture


def props(client, m, kind=None):
    r = client.get(f"/api/meetings/{m.id}/memory-proposals")
    assert r.status_code == 200, r.text
    return [p for p in r.json()["proposals"] if kind is None or p["kind"] == kind]


def answer(client, m, key, action, content=None):
    return client.post(f"/api/meetings/{m.id}/memory-proposals", json={"items": [{"key": key, "action": action} | ({"content": content} if content else {})]})


def snapshot(db):
    db.expire_all()
    return [(a.id, a.assignee, a.due_date, a.status) for a in db.scalars(select(ActionItem).order_by(ActionItem.id))]


def test_proposals_only_nothing_changes_before_approval(client, db, data):  # noqa: F811
    before = snapshot(db)
    rules.sync_project(db, data["P"].id)
    m1, m2, m3, _ = data["M"]
    t1 = data["T"][0]
    (a,) = props(client, m2, "TASK_ASSIGNEE")
    assert (a["before"], a["after"], a["target"]["record_id"], a["target"]["meeting_id"], a["editable"]) == ("박정우", "이지은", t1.id, m1.id, True)
    (d,) = props(client, m2, "TASK_DUE")
    assert (d["before"], d["after"], d["content"]) == (None, "2026-11-25", "2026-11-25")
    assert not props(client, m3, "TASK_DUE") and not props(client, m3, "TASK_ASSIGNEE")  # relative deadline; same person
    client.post(f"/api/projects/{data['P'].id}/findings/rescan")
    assert snapshot(db) == before  # scenario 9
    assert db.scalar(select(func.count()).select_from(ActionItemHistory)) == 0


def test_accept_assignee_writes_earlier_task_with_evidence(client, db, data):  # noqa: F811
    rules.sync_project(db, data["P"].id)
    m1, m2 = data["M"][:2]
    t1 = data["T"][0]
    (a,) = props(client, m2, "TASK_ASSIGNEE")
    r = answer(client, m2, a["key"], "accept")
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ActionItem, t1.id).assignee == "이지은"
    (h,) = db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id == t1.id))
    assert (h.field, h.old_value, h.new_value, h.source) == ("assignee", "박정우", "이지은", "APPROVAL") and "2026-11-10 「2차」 00:03:00" in h.evidence
    assert db.scalar(select(MeetingRelation).where(MeetingRelation.source_meeting_id == m1.id, MeetingRelation.target_meeting_id == m2.id))
    assert db.scalar(select(ContinuityFinding.review_status).where(ContinuityFinding.proposal_key == a["key"])) == "APPLIED"
    assert not props(client, m2, "TASK_ASSIGNEE")
    assert answer(client, m2, a["key"], "accept").status_code == 409  # already answered


def test_accept_edited_due_date_and_answers_survive_rechecks(client, db, data):  # noqa: F811
    rules.sync_project(db, data["P"].id)
    m2 = data["M"][1]
    t1 = data["T"][0]
    (d,) = props(client, m2, "TASK_DUE")
    assert answer(client, m2, d["key"], "accept", "11/26").status_code == 422
    db.expire_all()
    assert db.get(ActionItem, t1.id).due_date is None
    assert answer(client, m2, d["key"], "accept", "2026-11-26").status_code == 200  # user corrected the date
    db.expire_all()
    assert db.get(ActionItem, t1.id).due_date == date(2026, 11, 26)
    rules.sync_project(db, data["P"].id)
    assert db.scalar(select(ContinuityFinding.review_status).where(ContinuityFinding.proposal_key == d["key"])) == "APPLIED"
    assert not props(client, m2, "TASK_DUE")


def test_reject_is_remembered_and_changes_nothing(client, db, data):  # noqa: F811
    rules.sync_project(db, data["P"].id)
    m2 = data["M"][1]
    before = snapshot(db)
    (a,) = props(client, m2, "TASK_ASSIGNEE")
    assert answer(client, m2, a["key"], "reject").status_code == 200
    rules.sync_project(db, data["P"].id)
    assert not props(client, m2, "TASK_ASSIGNEE") and snapshot(db) == before
    assert db.scalar(select(ContinuityFinding.review_status).where(ContinuityFinding.proposal_key == a["key"])) == "REJECTED"


def test_no_proposal_when_already_done_or_closed(client, db, data):  # noqa: F811
    rules.sync_project(db, data["P"].id)
    m2 = data["M"][1]
    t1 = data["T"][0]
    assert client.patch(f"/api/tasks/{t1.id}", json={"due_date": "2026-11-25"}).status_code == 200  # the user set it on the tasks screen
    assert not props(client, m2, "TASK_DUE") and props(client, m2, "TASK_ASSIGNEE")
    assert client.patch(f"/api/tasks/{t1.id}", json={"assignee": "이지은"}).status_code == 200
    assert not props(client, m2, "TASK_ASSIGNEE")  # already what the meeting said
    assert client.patch(f"/api/tasks/{t1.id}", json={"assignee": "박정우"}).status_code == 200
    assert props(client, m2, "TASK_ASSIGNEE")
    assert client.patch(f"/api/tasks/{t1.id}", json={"status": "COMPLETED"}).status_code == 200
    assert not props(client, m2, "TASK_ASSIGNEE")  # a finished task is not reassigned


def test_timeline_chain_mentions_and_scope(client, db, data):  # noqa: F811
    t1, t2, t3 = data["T"]
    q = data["Q"]
    decoy = db.scalar(select(ActionItem).where(ActionItem.project_id == q.id))
    decoy.related_action_item_id = t1.id  # a (wrong) link across projects must not pull it in
    db.commit()
    rules.sync_project(db, data["P"].id)
    findings_sync = __import__("app.intelligence.findings", fromlist=["sync_meeting"])
    for m in data["M"]:
        findings_sync.sync_meeting(db, m)  # task mentions (RAISED / CONTINUED)
    tl = client.get(f"/api/tasks/{t3.id}/timeline").json()
    ids = [c["id"] for c in tl["chain"]]
    assert ids[:3] == [t1.id, t2.id, t3.id] and decoy.id not in ids and len(ids) == 4  # + the 12-08 task that continues it
    assert [c["current"] for c in tl["chain"]][:3] == [False, False, True]
    assert {m["kind"] for m in tl["mentions"]} >= {"RAISED", "CONTINUED"} and all(m["meeting_title"] for m in tl["mentions"])
    assert tl["meetings_mentioned"] == 4 and tl["completed"] is False
    assert {f["aspect"] for f in tl["findings"]} >= {"ASSIGNEE", "SCHEDULE", "MENTION"}
    assert client.get(f"/api/tasks/{'0' * 32}/timeline").status_code == 404
    assert tracking.chain_ids(db, decoy) == {decoy.id}


def test_task_list_marks_repeated_unfinished(client, db, data):  # noqa: F811
    rules.sync_project(db, data["P"].id)
    rows = {t["id"]: t for t in client.get("/api/tasks", params={"project": data["P"].id}).json()}
    t1, t2, t3 = data["T"]
    assert rows[t3.id]["repeated_meetings"] == 4  # the latest count of the chain (the 12-08 meeting makes it 4)
    assert rows[t1.id]["repeated_meetings"] == 4
    other = client.get("/api/tasks", params={"project": data["Q"].id}).json()
    assert all(t["repeated_meetings"] is None for t in other)


def test_proposed_due():
    assert tracking.proposed_due("11월 25일까지", date(2026, 11, 10)) == date(2026, 11, 25)
    assert tracking.proposed_due("1월 5일", date(2026, 11, 10)) == date(2027, 1, 5)  # next year
    assert tracking.proposed_due("2025-12-01", date(2026, 11, 10)) == date(2025, 12, 1)  # written year wins
    assert tracking.proposed_due("다음 주 금요일", date(2026, 11, 10)) is None
    assert tracking.proposed_due("11월 20일 또는 11월 25일", date(2026, 11, 10)) is None
    assert tracking.proposed_due("2월 30일", date(2026, 11, 10)) is None
