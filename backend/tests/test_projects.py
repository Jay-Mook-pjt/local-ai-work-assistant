"""PHASE 8-1: project management DB + API."""

from sqlalchemy import inspect, select, text

from app.db.session import _add_missing_columns, engine
from app.models import ActionItem, Meeting, MeetingMinutes, ProjectDecision, ProjectMemory
from tests.conftest import make_meeting, sqlite_only


def make_project(client, **overrides) -> dict:
    body = {
        "name": "방카슈랑스 테스트 자동화",
        "project_code": "BANCA-01",
        "description": "상품설명서 검증 자동화",
        "customer_name": "OO생명",
        "manager": "박정우 책임",
        "start_date": "2026-10-01",
        "end_date": "2026-12-31",
        "status": "IN_PROGRESS",
        "keywords": ["CheckMATE", " RPA ", "rpa", ""],
    } | overrides
    r = client.post("/api/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def link(db, meeting_id: str, project_id: str | None) -> None:
    """Direct link for 8-1 tests (the linking API arrives in PHASE 8-3)."""
    db.get(Meeting, meeting_id).project_id = project_id
    db.commit()


def add_action(db, meeting_id: str, task: str, status: str) -> None:
    db.add(ActionItem(meeting_id=meeting_id, task=task, status=status))
    db.commit()


# --- test 1: create ----------------------------------------------------------------


def test_create_project_with_all_fields(client):
    p = make_project(client)
    assert len(p["id"]) == 32 and p["project_code"] == "BANCA-01" and p["status"] == "IN_PROGRESS"
    assert p["keywords"] == ["CheckMATE", "RPA"]  # trimmed, blank and case-duplicate removed
    assert (p["meeting_count"], p["open_action_count"], p["last_meeting_date"]) == (0, 0, None)
    assert client.get(f"/api/projects/{p['id']}").json()["name"] == "방카슈랑스 테스트 자동화"


def test_project_validation(client):
    ok = {"name": "x", "project_code": "X1"}
    assert client.post("/api/projects", json=ok | {"name": "   "}).status_code == 422
    for bad in ("", "한글코드", "-lead", "a b", "../x", "x" * 51):
        assert client.post("/api/projects", json=ok | {"project_code": bad}).status_code == 422, bad
    assert client.post("/api/projects", json=ok | {"status": "DONE"}).status_code == 422
    assert client.post("/api/projects", json=ok | {"start_date": "2026-12-01", "end_date": "2026-11-01"}).status_code == 422
    assert client.post("/api/projects", json=ok | {"keywords": ["a\nb"]}).status_code == 422
    assert client.get("/api/projects/abc").status_code == 422
    assert client.get("/api/projects/" + "0" * 32).status_code == 404


def test_project_code_is_unique_case_insensitive(client):
    p = make_project(client)
    assert client.post("/api/projects", json={"name": "다른", "project_code": "banca-01"}).status_code == 409
    other = make_project(client, project_code="OTHER")
    r = client.put(f"/api/projects/{other['id']}", json={"name": "다른", "project_code": "BANCA-01"})
    assert r.status_code == 409
    assert client.put(f"/api/projects/{p['id']}", json={"name": "이름 변경", "project_code": "BANCA-01"}).status_code == 200


# --- list: stats scoped per project (test 3 at the aggregate level) -------------------


def test_list_stats_are_scoped_to_each_project(client, db):
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B", name="다른 프로젝트")
    m1 = make_meeting(client, meeting_date="2026-11-10")
    m2 = make_meeting(client, meeting_date="2026-11-20")
    m3 = make_meeting(client, meeting_date="2026-11-25")  # project B
    m4 = make_meeting(client, meeting_date="2026-11-30")  # no project
    for m, pid in ((m1, a["id"]), (m2, a["id"]), (m3, b["id"])):
        link(db, m["id"], pid)
    add_action(db, m1["id"], "열린 업무", "PENDING")
    add_action(db, m1["id"], "지연", "DELAYED")
    add_action(db, m2["id"], "완료(기존 값)", "DONE")
    add_action(db, m2["id"], "완료", "COMPLETED")
    add_action(db, m2["id"], "취소", "CANCELLED")
    add_action(db, m3["id"], "B 업무", "PENDING")
    add_action(db, m4["id"], "미지정 회의 업무", "PENDING")

    rows = {p["project_code"]: p for p in client.get("/api/projects").json()}
    assert (rows["A"]["meeting_count"], rows["A"]["open_action_count"], rows["A"]["last_meeting_date"]) == (2, 2, "2026-11-20")
    assert (rows["B"]["meeting_count"], rows["B"]["open_action_count"], rows["B"]["last_meeting_date"]) == (1, 1, "2026-11-25")
    assert [p["project_code"] for p in client.get("/api/projects").json()] == ["B", "A"]  # latest meeting first


def test_search_and_status_filter(client):
    make_project(client, project_code="A", keywords=["CheckMATE"])
    make_project(client, project_code="B", name="RDA 개인비서", customer_name="내부", keywords=[], description="")
    make_project(client, project_code="OLD", name="종료", status="ARCHIVED", keywords=[], description="")
    codes = lambda **params: sorted(p["project_code"] for p in client.get("/api/projects", params=params).json())  # noqa: E731
    assert codes() == ["A", "B"]  # archived hidden by default
    assert codes(include_archived=True) == ["A", "B", "OLD"]
    assert codes(status="ARCHIVED") == ["OLD"]
    assert codes(q="checkmate") == ["A"]  # keywords
    assert codes(q="RDA") == ["B"]
    assert codes(q="내부") == ["B"]  # customer
    assert codes(q="%") == []  # wildcard is literal
    assert client.get("/api/projects", params={"status": "NOPE"}).status_code == 422


def test_archive_keeps_meetings(client, db):
    p = make_project(client)
    m = make_meeting(client)
    link(db, m["id"], p["id"])
    body = {k: p[k] for k in ("name", "project_code", "description", "customer_name", "manager", "start_date", "end_date", "keywords")}
    r = client.put(f"/api/projects/{p['id']}", json=body | {"status": "ARCHIVED"})
    assert r.status_code == 200 and r.json()["status"] == "ARCHIVED" and r.json()["meeting_count"] == 1


# --- delete: confirmation, meetings are never deleted -----------------------------


def test_delete_requires_code_and_keeps_meetings(client, db):
    p = make_project(client)
    m = make_meeting(client)
    link(db, m["id"], p["id"])
    add_action(db, m["id"], "업무", "PENDING")
    db.get(ActionItem, db.scalar(select(ActionItem.id))).project_id = p["id"]
    db.add(MeetingMinutes(meeting_id=m["id"], meeting_summary="보존될 회의록"))
    db.add(ProjectDecision(project_id=p["id"], meeting_id=m["id"], decision_content="결정"))
    db.add(ProjectMemory(project_id=p["id"], memory_type="NOTE", memory_content="메모"))
    db.commit()

    pv = client.get(f"/api/projects/{p['id']}/delete-preview").json()
    assert (pv["meetings_unlinked"], pv["action_items_unlinked"], pv["decisions_deleted"], pv["memories_deleted"]) == (1, 1, 1, 1)
    assert pv["confirm_with"] == "BANCA-01"

    for bad in (None, "", "banca-01", "WRONG"):
        params = {} if bad is None else {"confirm_code": bad}
        assert client.delete(f"/api/projects/{p['id']}", params=params).status_code == 409
    assert client.get(f"/api/projects/{p['id']}").status_code == 200  # still there

    r = client.delete(f"/api/projects/{p['id']}", params={"confirm_code": "BANCA-01"})
    assert r.status_code == 200 and r.json() == {"deleted": True, "meetings_unlinked": 1}
    assert client.get(f"/api/projects/{p['id']}").status_code == 404
    db.expire_all()
    kept = client.get(f"/api/meetings/{m['id']}")
    assert kept.status_code == 200 and kept.json()["project_id"] is None
    assert db.scalar(select(MeetingMinutes.meeting_summary).where(MeetingMinutes.meeting_id == m["id"])) == "보존될 회의록"
    assert db.scalar(select(ActionItem.project_id)) is None and db.scalar(select(ActionItem.task)) == "업무"
    assert db.scalar(select(ProjectDecision.id)) is None and db.scalar(select(ProjectMemory.id)) is None


def test_deleting_a_meeting_does_not_touch_the_project(client, db):
    p = make_project(client)
    m = make_meeting(client)
    link(db, m["id"], p["id"])
    assert client.delete(f"/api/meetings/{m['id']}").status_code == 204
    assert client.get(f"/api/projects/{p['id']}").json()["meeting_count"] == 0


# --- migration --------------------------------------------------------------------


@sqlite_only
def test_migration_adds_project_columns_with_fk_and_index_without_data_loss():
    """An existing (pre-PHASE 8) database: meetings/action_items without the new columns."""
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        conn.execute(text('DROP TABLE "action_items"'))
        conn.execute(text(
            'CREATE TABLE "action_items" (id VARCHAR(32) PRIMARY KEY, meeting_id VARCHAR(32) REFERENCES meetings(id) ON DELETE CASCADE, '
            "position INTEGER, task TEXT, assignee VARCHAR(200), deadline VARCHAR(200), status VARCHAR(20), evidence TEXT, timestamp VARCHAR(20))"
        ))
        conn.execute(text("INSERT INTO meetings (id, title, meeting_date, attendees, purpose, agenda, instructions, status, created_at, updated_at) "
                          "VALUES ('m1', '기존 회의', '2026-11-01', '[]', '', '[]', '', 'COMPLETED', '2026-11-01', '2026-11-01')"))
        conn.execute(text("INSERT INTO action_items VALUES ('a1', 'm1', 0, '기존 업무', '김민수', '내일', 'DONE', '', '00:00:10')"))
    engine.dispose()  # that pooled connection still has foreign_keys=OFF; new connections get the app's pragmas again
    _add_missing_columns()
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("action_items")}
    assert {"project_id", "task_description", "source_meeting_id", "related_action_item_id", "created_at", "updated_at"} <= cols
    with engine.connect() as conn:  # the SQLAlchemy inspector does not report ON DELETE on SQLite
        fks = {(r[3], r[2], r[6]) for r in conn.execute(text("PRAGMA foreign_key_list(action_items)"))}
    assert ("project_id", "projects", "SET NULL") in fks and ("related_action_item_id", "action_items", "SET NULL") in fks
    assert "ix_action_items_project_id" in {i["name"] for i in insp.get_indexes("action_items")}
    assert "ix_meetings_project_id" in {i["name"] for i in insp.get_indexes("meetings")}
    with engine.connect() as conn:
        row = conn.execute(text("SELECT task, status, assignee, project_id FROM action_items WHERE id='a1'")).one()
    assert tuple(row) == ("기존 업무", "DONE", "김민수", None)  # existing values untouched
    _add_missing_columns()  # idempotent


# --- PHASE 8-2: detail tabs, strictly scoped ------------------------------------------


def test_detail_tabs_only_show_this_projects_data(client, db):
    from app.models import ProjectIssue  # noqa: PLC0415

    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    ma = make_meeting(client, title="A 회의", meeting_date="2026-11-10")
    mb = make_meeting(client, title="B 회의", meeting_date="2026-11-11")
    mx = make_meeting(client, title="미지정 회의", meeting_date="2026-11-12")
    link(db, ma["id"], a["id"])
    link(db, mb["id"], b["id"])
    for m, tag in ((ma, "A"), (mb, "B"), (mx, "X")):
        db.add(MeetingMinutes(meeting_id=m["id"], meeting_summary=tag, decisions=[{"content": f"{tag} 결정", "evidence": f"{tag} 근거", "timestamp": "00:01:00"}],
                              open_issues=[f"{tag} 미결"], next_meeting_checks=[f"{tag} 확인"]))
        add_action(db, m["id"], f"{tag} 업무", "PENDING")
    add_action(db, ma["id"], "A 완료 업무", "DONE")
    db.add(ProjectDecision(project_id=a["id"], meeting_id=ma["id"], decision_content="A 확정 결정"))
    db.add(ProjectDecision(project_id=a["id"], meeting_id=ma["id"], decision_content="A AI 제안", review_status="PROPOSED"))
    db.add(ProjectDecision(project_id=b["id"], meeting_id=mb["id"], decision_content="B 확정 결정"))
    db.add(ProjectIssue(project_id=b["id"], issue_title="B 이슈"))
    db.add(ProjectMemory(project_id=a["id"], memory_type="NOTE", memory_content="A 메모", importance=5))
    db.add(ProjectMemory(project_id=a["id"], memory_type="NOTE", memory_content="A 제안 메모", review_status="PROPOSED"))
    db.add(ProjectMemory(project_id=b["id"], memory_type="NOTE", memory_content="B 메모"))
    db.commit()
    base = f"/api/projects/{a['id']}"

    assert [m["title"] for m in client.get(f"{base}/meetings").json()] == ["A 회의"]
    tasks = client.get(f"{base}/action-items").json()
    assert [t["task"] for t in tasks] == ["A 업무", "A 완료 업무"]  # open first
    assert tasks[0]["meeting_title"] == "A 회의" and tasks[0]["meeting_date"] == "2026-11-10"
    dec = client.get(f"{base}/decisions").json()
    assert [d["decision_content"] for d in dec["confirmed"]] == ["A 확정 결정"]  # PROPOSED excluded
    assert [(d["content"], d["evidence"], d["meeting_id"]) for d in dec["recorded"]] == [("A 결정", "A 근거", ma["id"])]
    iss = client.get(f"{base}/issues").json()
    assert iss["confirmed"] == []
    assert sorted((i["content"], i["kind"]) for i in iss["recorded"]) == [("A 미결", "open_issue"), ("A 확인", "next_meeting_check")]
    assert [m["memory_content"] for m in client.get(f"{base}/memory").json()] == ["A 메모"]
    blob = " ".join(client.get(f"{base}/{t}").text for t in ("meetings", "action-items", "decisions", "issues", "memory"))
    assert "B " not in blob and "X " not in blob and "미지정" not in blob
    assert client.get(f"/api/projects/{'0' * 32}/decisions").status_code == 404


# --- PHASE D: goal / memo / documents tab ------------------------------------------------------


def test_goal_and_memo(client):
    p = make_project(client, goal="  12월까지 전 상품 자동화  ", memo="고객 담당: 김부장\n주간 회의는 화요일")
    assert p["goal"] == "12월까지 전 상품 자동화" and p["memo"].startswith("고객 담당")
    body = {k: p[k] for k in ("name", "project_code", "description", "customer_name", "manager", "start_date", "end_date", "status", "keywords")}
    r = client.put(f"/api/projects/{p['id']}", json=body | {"goal": "", "memo": "변경된 메모"})
    assert r.status_code == 200 and (r.json()["goal"], r.json()["memo"]) == ("", "변경된 메모")
    r = client.put(f"/api/projects/{p['id']}", json=body)  # older clients without the new fields still work
    assert r.status_code == 200
    assert client.post("/api/projects", json={"name": "x", "project_code": "X9", "memo": "m" * 20001}).status_code == 422


def test_existing_projects_without_goal_or_memo_still_load(client, db):
    from app.models import Project  # noqa: PLC0415

    db.add(Project(project_code="OLD", name="기존 프로젝트"))  # rows created before PHASE D have NULL goal/memo
    db.commit()
    rows = client.get("/api/projects").json()
    assert rows[0]["goal"] in (None, "") and rows[0]["memo"] in (None, "")


def test_documents_tab_lists_only_this_projects_minutes_docx(client, db):
    a = make_project(client, project_code="A")
    b = make_project(client, project_code="B")
    ma = make_meeting(client, title="A 회의")
    mb = make_meeting(client, title="B 회의")
    link(db, ma["id"], a["id"])
    link(db, mb["id"], b["id"])
    for m in (ma, mb):
        client.put(f"/api/meetings/{m['id']}/minutes", json={"meeting_summary": "요약"})
        assert client.post(f"/api/meetings/{m['id']}/export").status_code in (200, 201)
    docs = client.get(f"/api/projects/{a['id']}/exports").json()
    assert [(d["meeting_title"], d["filename"].endswith(".docx")) for d in docs] == [("A 회의", True)]
    assert client.get(f"/api/projects/{'0' * 32}/exports").status_code == 404
