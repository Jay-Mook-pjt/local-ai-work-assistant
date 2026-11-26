"""SI-F: deliverable types, deliverables, file versions (as knowledge documents), states, approval by the named
approver or a PM, gaps (missing / overdue), guards on the document feature, permissions."""

import io
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import ApprovalRequest, Deliverable, DeliverableType, KnowledgeDocument, Project
from tests.test_knowledge import run_jobs
from tests.test_si_access import uid, user_client

TYPES = {"PROJECT_PLAN", "REQUIREMENTS_SPEC", "FUNCTIONAL_DESIGN", "TEST_PLAN", "TEST_CASES", "TEST_RESULT", "COMPLETION_REPORT", "OPERATION_MANUAL"}


@pytest.fixture
def seeded(db):
    """The common types as migration 0005 inserts them (tests start from create_all)."""
    import importlib.util

    from app.db import migrate
    from app.db.session import engine

    spec = importlib.util.spec_from_file_location("m0005", migrate.MIGRATIONS_DIR / "0005_deliverable_types.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for _ in range(2):  # idempotent
        with engine.begin() as conn:
            mod.upgrade(conn)
    return {t.code: t.id for t in db.scalars(select(DeliverableType))}


@pytest.fixture
def g(client, db, seeded):
    pid = client.post("/api/projects", json={"name": "산출물 프로젝트", "project_code": "DLV"}).json()["id"]
    team = {}
    for name, role in (("pl", "PL"), ("kim", "MEMBER"), ("lee", "MEMBER")):
        team[name] = user_client(db, name)
        client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, name), "project_role": role})
    return {"pid": pid, "team": team, "T": seeded}


def new(client, pid, type_id, title="요구사항 정의서", **kw):
    r = client.post(f"/api/projects/{pid}/deliverables", json={"title": title, "type_id": type_id} | kw)
    assert r.status_code == 201, r.text
    return r.json()


def upload(client, did, text="내용", name="spec.txt", **form):
    return client.post(f"/api/deliverables/{did}/versions", files={"file": (name, io.BytesIO(text.encode()), "text/plain")}, data=form)


def go(client, did, to, note=None, **kw):
    return client.post(f"/api/deliverables/{did}/transition", json={"to": to, "note": note} | kw)


def test_migration_seeds_thirteen_common_types(client, db, seeded):
    assert len(seeded) == 13 and {t.code for t in db.scalars(select(DeliverableType).where(DeliverableType.required_default.is_(True)))} == TYPES
    pid = client.post("/api/projects", json={"name": "x", "project_code": "X"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/deliverable-types", json={"name": "인터페이스 정의서", "default_phase": "설계", "required": True})
    assert r.status_code == 201 and r.json()["common"] is False
    assert client.post(f"/api/projects/{pid}/deliverable-types", json={"name": "기능 설계서"}).status_code == 409  # same as a common type
    names = [t["name"] for t in client.get(f"/api/projects/{pid}/deliverable-types").json()]
    assert names[0] == "프로젝트 계획서" and names[-1] == "인터페이스 정의서" and len(names) == 14
    other = client.post("/api/projects", json={"name": "y", "project_code": "Y"}).json()["id"]
    assert len(client.get(f"/api/projects/{other}/deliverable-types").json()) == 13  # a project type stays in its project
    assert client.post(f"/api/projects/{other}/deliverables", json={"title": "x", "type_id": r.json()["id"]}).status_code == 422


def test_versions_are_documents_and_drive_the_status(client, db, g):
    d = new(client, g["pid"], g["T"]["REQUIREMENTS_SPEC"], due_date=(date.today() + timedelta(days=5)).isoformat())
    assert (d["status"], d["required"], d["current_version"], d["type_name"]) == ("PLANNED", True, 0, "요구사항 정의서")  # required from the type
    assert go(client, d["id"], "REVIEW").status_code == 409  # PLANNED → REVIEW is not a move
    r = upload(client, d["id"], "요구사항 정의서 초안 - 계약 목록 조회 화면은 계약번호와 상품명으로 검색한다", note="초안")
    assert r.status_code == 201 and r.json() == {"version": 1, "document_id": r.json()["document_id"], "status": "WRITING"}  # first file: writing
    doc = db.get(KnowledgeDocument, r.json()["document_id"])
    assert (doc.project_id, doc.title, doc.text_status) == (g["pid"], "요구사항 정의서 v1", "PENDING")
    run_jobs()
    db.expire_all()
    assert db.get(KnowledgeDocument, doc.id).text_status == "EXTRACTED"  # indexed and searchable like any project document
    assert upload(client, d["id"], "요구사항 정의서 초안 - 계약 목록 조회 화면은 계약번호와 상품명으로 검색한다").status_code == 409  # the same file again
    assert upload(client, d["id"], "x", name="a.exe").status_code == 415
    assert client.post(f"/api/deliverables/{d['id']}/versions", data={"note": "파일 없음"}).status_code == 422
    other_doc = client.post(f"/api/projects/{g['pid']}/documents", files={"file": ("old.txt", io.BytesIO(b"existing"), "text/plain")}).json()["id"]
    r = client.post(f"/api/deliverables/{d['id']}/versions", data={"document_id": other_doc})
    assert r.status_code == 201 and r.json()["version"] == 2  # an already uploaded project document
    assert client.post(f"/api/deliverables/{d['id']}/versions", data={"document_id": other_doc}).status_code == 409
    vs = client.get(f"/api/deliverables/{d['id']}").json()["versions"]
    assert [(v["version"], v["filename"], v["note"]) for v in vs] == [(2, "old.txt", None), (1, "spec.txt", "초안")]


def test_review_approval_by_named_approver_and_resubmission(client, db, g):
    kim, lee, pl = g["team"]["kim"], g["team"]["lee"], g["team"]["pl"]
    d = new(client, g["pid"], g["T"]["FUNCTIONAL_DESIGN"], "기능 설계서", author_user_id=uid(db, "kim"), approver_user_id=uid(db, "lee"))["id"]
    assert go(kim, d, "WRITING").status_code == 200  # the author
    upload(kim, d, "기능 설계 v1")  # any member may add a version
    assert go(lee, d, "REVIEW").status_code == 403  # not the author
    assert go(kim, d, "REVIEW").json()["status"] == "REVIEW"
    a = kim.post(f"/api/deliverables/{d}/request-approval").json()["approval_id"]
    assert pl.post(f"/api/approvals/{a}/approve").status_code == 403  # a PL who is not the approver
    assert lee.post(f"/api/approvals/{a}/approve").status_code == 200  # the named approver (a MEMBER)
    assert client.get(f"/api/deliverables/{d}").json()["status"] == "APPROVED"
    assert go(kim, d, "SUBMITTED").status_code == 403  # recording the submission is PM·PL
    r = go(pl, d, "SUBMITTED", submitted_to="고객사 PMO")
    assert (r.json()["status"], r.json()["submitted_at"], r.json()["submitted_to"]) == ("SUBMITTED", date.today().isoformat(), "고객사 PMO")
    assert client.delete(f"/api/deliverables/{d}").status_code == 409  # approved / submitted stay
    r = upload(kim, d, "기능 설계 v2 (고객 의견 반영)")
    assert r.json()["status"] == "REVIEW"  # a new file on a submitted deliverable needs review again
    a2 = pl.post(f"/api/deliverables/{d}/request-approval").json()["approval_id"]
    upload(kim, d, "기능 설계 v3")  # changed after the request
    assert client.post(f"/api/approvals/{a2}/approve").status_code == 409
    db.expire_all()
    assert db.get(ApprovalRequest, a2).status == "STALE"
    a3 = pl.post(f"/api/deliverables/{d}/request-approval").json()["approval_id"]
    assert client.post(f"/api/approvals/{a3}/approve").status_code == 200  # a PM may always approve
    h = [(x["field"], x["source"]) for x in client.get(f"/api/deliverables/{d}").json()["history"]]
    assert ("status", "APPROVAL") in h and ("status", "SYSTEM") in h


def test_reject_and_rework(client, db, g):
    kim, lee = g["team"]["kim"], g["team"]["lee"]
    d = new(client, g["pid"], g["T"]["TEST_PLAN"], "테스트 계획서", author_user_id=uid(db, "kim"), reviewer_user_id=uid(db, "lee"))["id"]
    upload(kim, d)
    go(kim, d, "REVIEW")
    assert go(lee, d, "WRITING").status_code == 422  # the reviewer sends it back — with a reason
    assert go(lee, d, "WRITING", "범위 누락").json()["status"] == "WRITING"
    go(kim, d, "REVIEW")
    assert go(kim, d, "REJECTED", "x").status_code == 403  # rejecting is the approver's / PM's
    assert go(client, d, "REJECTED", "형식 불일치").json()["status"] == "REJECTED"
    assert go(kim, d, "WRITING").json()["status"] == "WRITING"
    assert go(client, d, "APPROVED").status_code == 422


def test_gaps_missing_and_overdue(client, db, g):
    pid = g["pid"]
    assert client.get(f"/api/projects/{pid}/deliverables/gaps").json()["judged"] is False  # no phases yet
    client.post(f"/api/projects/{pid}/phases/template")
    phases = {p["name"]: p["id"] for p in client.get(f"/api/projects/{pid}/phases").json()["phases"]}
    client.patch(f"/api/projects/{pid}/phases/{phases['착수']}", json={"status": "DONE"})
    client.patch(f"/api/projects/{pid}/phases/{phases['분석']}", json={"status": "IN_PROGRESS"})
    client.patch(f"/api/projects/{pid}/phases/{phases['설계']}", json={"planned_start": (date.today() - timedelta(days=1)).isoformat()})
    new(client, pid, g["T"]["PROJECT_PLAN"], "수행계획서", due_date=(date.today() - timedelta(days=3)).isoformat())
    gp = client.get(f"/api/projects/{pid}/deliverables/gaps").json()
    assert {m["type_name"] for m in gp["missing"]} == {"요구사항 정의서", "기능 설계서"}  # 착수 has its plan; 업무 분석서 is optional
    assert [(o["title"], o["days_overdue"]) for o in gp["overdue"]] == [("수행계획서", 3)]
    assert gp["required_total"] == 1 and gp["required_done"] == 0
    row = next(r for r in client.get("/api/portfolio").json()["projects"] if r["id"] == pid)
    assert row["deliverables"] == {"total": 1, "overdue": 1, "missing": 2, "required_done": 0, "required_total": 1}


def test_document_guards_and_project_delete(client, db, g):
    d = new(client, g["pid"], g["T"]["TEST_CASES"], "테스트 케이스")["id"]
    doc = upload(client, d).json()["document_id"]
    r = client.delete(f"/api/knowledge-documents/{doc}")
    assert r.status_code == 409 and "산출물" in r.json()["detail"]
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    assert client.patch(f"/api/knowledge-documents/{doc}", json={"project_id": other}).status_code == 409
    assert client.patch(f"/api/knowledge-documents/{doc}", json={"title": "제목만 변경"}).status_code == 200  # renaming still works
    free = client.post(f"/api/projects/{g['pid']}/documents", files={"file": ("free.txt", io.BytesIO(b"free"), "text/plain")}).json()["id"]
    assert client.delete(f"/api/knowledge-documents/{free}").status_code == 204  # other documents unchanged
    client.delete(f"/api/deliverables/{d}")
    assert "산출물 1건" in client.get(f"/api/projects/{g['pid']}/delete-preview").json()["blocked_reason"]
    db.expire_all()
    assert db.get(Deliverable, d).deleted_at is not None and db.get(KnowledgeDocument, doc) is not None  # the file stays


def test_permissions_people_and_links(client, db, g):
    kim = g["team"]["kim"]
    assert kim.post(f"/api/projects/{g['pid']}/deliverables", json={"title": "x", "type_id": g["T"]["TEST_PLAN"]}).status_code == 403
    assert client.post(f"/api/projects/{g['pid']}/deliverables", json={"title": "x", "type_id": g["T"]["TEST_PLAN"], "approver_user_id": "0" * 32}).status_code == 422
    d = new(client, g["pid"], g["T"]["TEST_PLAN"], "테스트 계획서", approver_name="고객사 QA 팀장")
    assert d["approver"] == "고객사 QA 팀장"
    assert kim.patch(f"/api/deliverables/{d['id']}", json={"title": "x"}).status_code == 403
    assert upload(kim, d["id"]).status_code == 201
    out = user_client(db, "out")
    assert out.get(f"/api/deliverables/{d['id']}").status_code == 404 and out.get("/api/deliverables").json() == []
    req = client.post(f"/api/projects/{g['pid']}/requirements", json={"title": "테스트 범위"}).json()
    r = client.post(f"/api/projects/{g['pid']}/links", json={"source_type": "DELIVERABLE", "source_id": d["id"], "relation_type": "IMPLEMENTS",
                                                              "target_type": "REQUIREMENT", "target_id": req["id"]})
    assert r.status_code == 201
    labels = [o["label"] for o in client.get(f"/api/projects/{g['pid']}/trace/objects", params={"type": "DELIVERABLE"}).json()]
    assert labels == ["테스트 계획서"]
    _ = Project


def test_edges_file_before_review_other_project_document_and_due_today(client, db, g):
    pid = g["pid"]
    d = new(client, pid, g["T"]["TEST_RESULT"], "테스트 결과서", due_date=date.today().isoformat())
    assert go(client, d["id"], "WRITING").status_code == 200
    r = go(client, d["id"], "REVIEW")
    assert r.status_code == 409 and "파일" in r.json()["detail"]  # nothing to review yet
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTH"}).json()["id"]
    foreign = client.post(f"/api/projects/{other}/documents", files={"file": ("x.txt", io.BytesIO(b"other project file"), "text/plain")}).json()["id"]
    assert client.post(f"/api/deliverables/{d['id']}/versions", data={"document_id": foreign}).status_code == 422
    assert client.get(f"/api/deliverables/{d['id']}").json()["overdue"] is False  # due today is not late
    assert client.get(f"/api/projects/{pid}/deliverables/gaps").json()["overdue"] == []
