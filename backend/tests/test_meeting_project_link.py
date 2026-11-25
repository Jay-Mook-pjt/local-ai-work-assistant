"""PHASE 8-3: meetings <-> projects."""

from sqlalchemy import select

from app.models import ActionItem, DocumentChunk, ProjectDecision, ProjectMemory
from tests.conftest import make_meeting, upload
from tests.test_jobs import engines  # noqa: F401 - fixture
from worker.main import run_once
from tests.test_projects import make_project

MINUTES = {
    "meeting_summary": "요약",
    "decisions": [],
    "action_items": [{"task": "약관 요청", "assignee": "박정우", "deadline": "내일"}, {"task": "재검증"}],
    "open_issues": [],
    "next_meeting_checks": [],
}


def put_project(client, mid, pid):
    return client.put(f"/api/meetings/{mid}/project", json={"project_id": pid})


def task_projects(db, mid):
    db.expire_all()
    return {a.project_id for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == mid))}


# test 2: meetings registered per project


def test_create_meeting_with_project_and_without(client):
    p = make_project(client)
    m = make_meeting(client, project_id=p["id"])
    assert m["project_id"] == p["id"]
    assert m["project"] == {"id": p["id"], "name": p["name"], "project_code": "BANCA-01", "status": "IN_PROGRESS"}
    free = make_meeting(client)  # a project is optional
    assert free["project_id"] is None and free["project"] is None
    assert client.get(f"/api/projects/{p['id']}").json()["meeting_count"] == 1


def test_create_meeting_rejects_unknown_malformed_or_archived_project(client):
    base = {"title": "x", "meeting_date": "2026-11-20"}
    assert client.post("/api/meetings", json=base | {"project_id": "0" * 32}).status_code == 404
    assert client.post("/api/meetings", json=base | {"project_id": "../../x"}).status_code == 422
    arch = make_project(client, project_code="OLD", status="ARCHIVED")
    r = client.post("/api/meetings", json=base | {"project_id": arch["id"]})
    assert r.status_code == 409 and "보관" in r.json()["detail"]
    assert client.get("/api/meetings").json() == []  # nothing half-created


def test_link_move_unlink_existing_meeting_and_tasks_follow(client, db):
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    m = make_meeting(client)
    assert client.put(f"/api/meetings/{m['id']}/minutes", json=MINUTES).status_code == 200
    assert task_projects(db, m["id"]) == {None}

    r = put_project(client, m["id"], a["id"])
    assert r.status_code == 200 and r.json()["project"]["project_code"] == "A"
    assert task_projects(db, m["id"]) == {a["id"]}
    assert put_project(client, m["id"], a["id"]).status_code == 200  # same project: no-op

    assert put_project(client, m["id"], b["id"]).json()["project_id"] == b["id"]
    assert task_projects(db, m["id"]) == {b["id"]}
    rows = {p["project_code"]: p for p in client.get("/api/projects").json()}
    assert (rows["A"]["meeting_count"], rows["B"]["meeting_count"], rows["B"]["open_action_count"]) == (0, 1, 2)

    assert put_project(client, m["id"], None).json()["project_id"] is None
    assert task_projects(db, m["id"]) == {None}
    assert client.get(f"/api/meetings/{m['id']}/minutes").json()["meeting_summary"] == "요약"  # minutes untouched


def test_edited_minutes_keep_tasks_in_the_meetings_project(client, db):
    p = make_project(client)
    m = make_meeting(client, project_id=p["id"])
    client.put(f"/api/meetings/{m['id']}/minutes", json=MINUTES)
    edited = MINUTES | {"action_items": [*MINUTES["action_items"], {"task": "새 업무"}]}
    client.put(f"/api/meetings/{m['id']}/minutes", json=edited)
    assert task_projects(db, m["id"]) == {p["id"]}


def test_ai_generated_tasks_get_the_project(client, db, media_dir, engines):
    p = make_project(client)
    m = make_meeting(client, project_id=p["id"])
    upload(client, m["id"], media_dir / "tone.wav", mime="audio/wav")
    client.post(f"/api/meetings/{m['id']}/analyze")
    run_once("w")
    assert client.get(f"/api/meetings/{m['id']}").json()["status"] == "COMPLETED"
    tasks = db.scalars(select(ActionItem).where(ActionItem.meeting_id == m["id"])).all()
    assert tasks and {t.project_id for t in tasks} == {p["id"]}


def test_link_errors(client):
    m = make_meeting(client)
    assert put_project(client, m["id"], "0" * 32).status_code == 404
    assert client.put(f"/api/meetings/{m['id']}/project", json={"project_id": "x"}).status_code == 422
    arch = make_project(client, project_code="OLD", status="ARCHIVED")
    assert put_project(client, m["id"], arch["id"]).status_code == 409
    assert client.put(f"/api/meetings/{'0' * 32}/project", json={"project_id": None}).status_code == 404


def test_cannot_move_meeting_whose_records_belong_to_its_project(client, db):
    """Strict scope: project A's confirmed records must not end up pointing at a meeting of B."""
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    m = make_meeting(client, project_id=a["id"])
    db.add(ProjectDecision(project_id=a["id"], meeting_id=m["id"], decision_content="A 결정"))
    db.add(ProjectMemory(project_id=a["id"], memory_type="NOTE", memory_content="A 메모", source_meeting_id=m["id"]))
    db.commit()
    for target in (b["id"], None):
        r = put_project(client, m["id"], target)
        assert r.status_code == 409 and "결정사항 1건" in r.json()["detail"] and "프로젝트 메모리 1건" in r.json()["detail"]
    assert client.get(f"/api/meetings/{m['id']}").json()["project_id"] == a["id"]


def test_moving_drops_stale_search_chunks(client, db):
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    m = make_meeting(client, project_id=a["id"])
    db.add(DocumentChunk(project_id=a["id"], meeting_id=m["id"], chunk_type="SUMMARY", chunk_content="A 색인"))
    db.commit()
    assert put_project(client, m["id"], b["id"]).status_code == 200
    db.expire_all()
    assert db.scalar(select(DocumentChunk.id)) is None


def test_meeting_list_filters_by_project(client):
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    ma = make_meeting(client, title="A", project_id=a["id"])
    mb = make_meeting(client, title="B", project_id=b["id"])
    mx = make_meeting(client, title="X")
    ids = lambda **params: {m["id"] for m in client.get("/api/meetings", params=params).json()}  # noqa: E731
    assert ids() == {ma["id"], mb["id"], mx["id"]}
    assert ids(project=a["id"]) == {ma["id"]}
    assert ids(project="none") == {mx["id"]}
    assert client.get("/api/meetings", params={"project": "bad"}).status_code == 422
