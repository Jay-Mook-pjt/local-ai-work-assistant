"""SI-K: every API route declares who may call it, and the declaration holds.

* every route carries an access.policy() declaration with a known rule (a route without one is refused);
* a logged-in user outside a project gets 403/404 from EVERY non-public, non-'login' route aimed at that
  project's objects (each kind of object really exists, so a 404 is the access check, not a missing row);
* a project member whose role lacks the declared permission gets 403 from every route that changes something;
* every 'admin' route refuses a non-admin.
"""

from __future__ import annotations

import re
import pytest
from fastapi.routing import APIRoute
from sqlalchemy import func, select

from app.core import access
from app.main import app
from app.models import (
    ActionItem,
    ApprovalRequest,
    AuditLog,
    DecisionThread,
    DecisionThreadItem,
    Document,
    Job,
    MeetingBriefing,
    RiskSignal,
    WorkflowExecution,
)
from tests.test_si_access import uid, user_client

ZERO = "0" * 32


def routes() -> list[APIRoute]:
    out: list[APIRoute] = []

    def walk(rs):
        for r in rs:
            if isinstance(r, APIRoute):
                out.append(r)
            elif getattr(r, "original_router", None) is not None:
                walk(r.original_router.routes)

    walk(app.routes)
    return out


def test_every_route_declares_a_known_policy():
    rs = [r for r in routes() if r.path.startswith("/api")]
    assert len(rs) > 240
    missing = [f"{sorted(r.methods)} {r.path}" for r in rs if access.route_policy(r.endpoint) is None]
    assert missing == []
    for r in rs:
        rule = access.route_policy(r.endpoint)
        assert rule in (access.PUBLIC, access.LOGIN, access.ADMIN) or rule in access.PERMISSIONS, (r.path, rule)
    public = {r.path for r in rs if access.route_policy(r.endpoint) == access.PUBLIC}
    assert public == {"/api/health", "/api/auth/status", "/api/auth/setup", "/api/auth/login", "/api/auth/logout"}
    # what only an ADMIN may change
    admin = {(m, r.path) for r in rs if access.route_policy(r.endpoint) == access.ADMIN for m in r.methods}
    for must in (("PUT", "/api/settings"), ("PUT", "/api/settings/risk"), ("PUT", "/api/knowledge/semantic"), ("POST", "/api/email/test-connection"),
                 ("GET", "/api/audit-logs"), ("POST", "/api/glossary"), ("DELETE", "/api/glossary/{term_id}"), ("POST", "/api/admin/users"),
                 ("POST", "/api/admin/backups"), ("PUT", "/api/admin/approval-policy")):
        assert must in admin, must
    assert all(p.startswith("/api/admin/") for m, p in admin if p.startswith("/api/admin")) and sum(1 for _, p in admin if p.startswith("/api/admin/")) == 12


def test_a_route_without_a_declaration_is_refused():
    """Fail closed: the app-level guard answers 403 for an undeclared route (simulated request)."""
    from fastapi import HTTPException
    from starlette.requests import Request

    def undeclared():  # pragma: no cover - never called
        return None

    req = Request({"type": "http", "method": "GET", "path": "/api/x", "headers": [], "query_string": b"", "endpoint": undeclared, "path_params": {}})
    req.state.user = None
    with pytest.raises(HTTPException) as e:
        access.project_path_guard(req, db=None)
    assert e.value.status_code == 403 and e.value.detail == "권한이 선언되지 않은 경로입니다."


# ---- one project with one object of every kind ------------------------------------------------------------


@pytest.fixture
def world(client, db):
    """Objects of every kind in project P (created by the admin 'tester'), plus a meeting without a project."""
    pid = client.post("/api/projects", json={"name": "숨은 프로젝트", "project_code": "HID"}).json()["id"]
    P = f"/api/projects/{pid}"
    m = client.post("/api/meetings", json={"title": "숨은 회의", "meeting_date": "2026-11-20", "project_id": pid}).json()
    loose = client.post("/api/meetings", json={"title": "개인 회의", "meeting_date": "2026-11-21"}).json()
    task = ActionItem(meeting_id=m["id"], task="숨은 업무", assignee="담당자", project_id=pid)
    job = Job(meeting_id=m["id"])
    doc = Document(meeting_id=m["id"], filename="회의록.docx", stored_path="exports/x.docx", size_bytes=1)
    brief = MeetingBriefing(project_id=pid, meeting_id=m["id"], created_by="tester")
    sig = RiskSignal(project_id=pid, signal_key="k", signal_type="OVERDUE_TASKS", level="HIGH", summary="s")
    thread = DecisionThread(project_id=pid, topic="t")
    wf = WorkflowExecution(workflow="meeting_followup", dedupe_key="k", created_by="tester", project_id=pid, status="WAITING")
    appr = ApprovalRequest(kind="REQUIREMENT_APPROVAL", title="t", proposed={}, project_id=pid, requested_by="tester")
    db.add_all([task, job, doc, brief, sig, thread, wf, appr])
    db.commit()
    item = DecisionThreadItem(thread_id=thread.id, source_ref="r", content="c")
    db.add(item)
    db.commit()
    kdoc = client.post(f"{P}/documents", files={"file": ("메모.txt", "숨은 내용".encode(), "text/plain")}).json()
    req = client.post(f"{P}/requirements", json={"title": "숨은 요구"}).json()
    cr = client.post(f"{P}/change-requests", json={"title": "숨은 변경"}).json()
    w1 = client.post(f"{P}/wbs", json={"title": "작업1"}).json()
    w2 = client.post(f"{P}/wbs", json={"title": "작업2"}).json()
    dep = client.post(f"{P}/wbs-dependencies", json={"predecessor_id": w1["id"], "successor_id": w2["id"]}).json()
    imp = client.post(f"/api/change-requests/{cr['id']}/impacts", json={"target_type": "WBS", "target_id": w1["id"]}).json()
    dtype = client.post(f"{P}/deliverable-types", json={"name": "숨은 산출물 유형"}).json()
    deliv = client.post(f"{P}/deliverables", json={"title": "숨은 산출물", "type_id": dtype["id"]}).json()
    case = client.post(f"{P}/test-cases", json={"title": "숨은 케이스"}).json()
    run = client.post(f"{P}/test-runs", json={"name": "1차", "case_ids": [case["id"]]}).json()
    defect = client.post(f"{P}/defects", json={"title": "숨은 결함"}).json()
    link = client.post(f"{P}/links", json={"source_type": "WBS", "source_id": w1["id"], "relation_type": "IMPLEMENTS", "target_type": "REQUIREMENT",
                                         "target_id": req["id"]}).json()
    phase = client.post(f"{P}/phases", json={"name": "안정화"}).json()
    contact = client.post("/api/contacts", json={"name": "숨은 사람", "email": "hidden@example.com", "project_id": pid}).json()
    report = client.post("/api/reports", json={"kind": "PROJECT", "project_id": pid}).json()
    tpl = client.post("/api/report-templates", json={"kind": "PROJECT", "name": "숨은 양식", "project_id": pid,
                                                     "sections": [{"key": "overview", "title": "개요"}]}).json()
    members = client.get(f"{P}/members").json()
    for x in (kdoc, req, cr, w1, dep, imp, deliv, case, run, defect, link, phase, contact, report, tpl):
        assert "id" in x, x
    return {"pid": pid, "meeting": m["id"], "loose": loose["id"], "task": task.id, "job": job.id, "doc": doc.id, "kdoc": kdoc["id"], "brief": brief.id,
            "signal": sig.id, "thread": thread.id, "titem": item.id, "wf": wf.id, "appr": appr.id, "req": req["id"], "cr": cr["id"], "wbs": w1["id"],
            "dep": dep["id"], "impact": imp["id"], "deliv": deliv["id"], "case": case["id"], "run": run["id"], "defect": defect["id"], "link": link["id"],
            "phase": phase["id"], "contact": contact["id"], "report": report["id"], "tpl": tpl["id"], "member": members[0]["id"]}


def fill(path: str, w: dict) -> str:
    """The route's path with the ids of the world's objects (ambiguous names resolved by the path)."""
    by_prefix = [
        ("/api/test-cases/", {"cid": w["case"]}), ("/api/test-runs/", {"rid": w["run"], "cid": w["case"]}), ("/api/defects/", {"did": w["defect"]}),
        ("/api/deliverables/", {"did": w["deliv"]}), ("/api/requirements/", {"rid": w["req"]}), ("/api/change-requests/", {"cid": w["cr"]}),
        ("/api/change-impacts/", {"iid": w["impact"]}), ("/api/wbs/", {"item_id": w["wbs"], "task_id": w["task"]}),
        ("/api/wbs-dependencies/", {"dep_id": w["dep"]}), ("/api/links/", {"link_id": w["link"]}), ("/api/decision-thread-items/", {"item_id": w["titem"]}),
        ("/api/decision-threads/", {"thread_id": w["thread"]}), ("/api/meetings/", {"id": w["meeting"], "meeting_id": w["meeting"], "mid": w["meeting"],
                                                                                    "item_id": w["task"], "record_id": ZERO}),
        ("/api/tasks/", {"task_id": w["task"]}), ("/api/documents/", {"doc_id": w["doc"]}), ("/api/knowledge-documents/", {"doc_id": w["kdoc"]}),
        ("/api/briefings/", {"briefing_id": w["brief"]}), ("/api/risk-signals/", {"signal_id": w["signal"]}), ("/api/jobs/", {"id": w["job"]}),
        ("/api/workflow-executions/", {"ex_id": w["wf"], "step": "approve"}), ("/api/approvals/", {"req_id": w["appr"]}),
        ("/api/contacts/", {"contact_id": w["contact"]}), ("/api/reports/", {"report_id": w["report"], "n": "1"}),
        ("/api/report-templates/", {"tid": w["tpl"]}), ("/api/projects/", {"project_id": w["pid"], "member_id": w["member"], "phase_id": w["phase"],
                                                                            "obj_type": "REQUIREMENT", "obj_id": w["req"], "briefing_id": w["brief"],
                                                                            "report_id": w["report"], "signal_id": w["signal"]}),
        ("/api/workflows/", {"name": "meeting_followup"}),
    ]
    for prefix, ids in by_prefix:
        if path.startswith(prefix):
            for k, v in ids.items():
                path = path.replace("{" + k + "}", v)
    return re.sub(r"\{[^}]+\}", ZERO, path)  # admin routes (users, organisations, terms, backups) are refused before any lookup


_SPEC: dict = {}


def _sample(schema: dict, spec: dict, depth: int = 0):
    """The smallest value that passes the schema (so the request reaches the route's own access check, not a 422)."""
    if "$ref" in schema:
        schema = spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            opts = [o for o in schema[key] if o.get("type") != "null"]
            return _sample(opts[0], spec, depth) if opts else None
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    t = schema.get("type")
    if t == "object" or "properties" in schema:
        if depth > 4:
            return {}
        return {k: _sample(v, spec, depth + 1) for k, v in schema.get("properties", {}).items() if k in schema.get("required", [])}
    if t == "array":
        n = schema.get("minItems", 0)
        return [_sample(schema.get("items", {}), spec, depth + 1) for _ in range(n)]
    if t == "integer":
        return max(1, schema.get("minimum", 1))
    if t == "number":
        return 1
    if t == "boolean":
        return True
    pat = schema.get("pattern", "")
    for cand in ("0" * 32, "2026-11-20", "0" * 64, "x" * max(1, schema.get("minLength", 1))):
        if (not pat or re.search(pat, cand)) and schema.get("minLength", 0) <= len(cand) <= schema.get("maxLength", 10**6):
            return cand
    if schema.get("format") == "date":
        return "2026-11-20"
    return "x" * max(1, schema.get("minLength", 1))


def _schema_body(path: str, method: str) -> dict:
    if not _SPEC:
        _SPEC.update(app.openapi())
    op = _SPEC["paths"].get(path, {}).get(method.lower(), {})
    sch = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
    v = _sample(sch, _SPEC) if sch else {}
    return v if isinstance(v, dict) else {}


def body_for(path: str, method: str, w: dict) -> dict:
    return _schema_body(path, method) | _target(path, w)


def _target(path: str, w: dict) -> dict:
    """A body naming the world's project / objects, so routes whose target is in the body are checked too."""
    if path in ("/api/meetings",):
        return {"title": "x", "meeting_date": "2026-11-22", "project_id": w["pid"]}
    if path == "/api/reports":
        return {"kind": "PROJECT", "project_id": w["pid"]}
    if path == "/api/report-templates":
        return {"kind": "PROJECT", "name": "x", "project_id": w["pid"], "sections": [{"key": "overview", "title": "개요"}]}
    if path == "/api/contacts":
        return {"name": "x", "email": "x@example.com", "project_id": w["pid"]}
    if path.startswith("/api/outbound/"):
        return {"kind": "PROJECT_STATUS", "project_id": w["pid"]} | ({"confirm": True} if path.endswith("/send") else {})
    if path == "/api/defects/{did}/transition":
        return {"to": "OPEN"}  # NEW → OPEN: a triage step (defect.manage)
    if path == "/api/search":
        return {"project_id": w["pid"], "query": "숨은"}
    if path == "/api/chat/sessions":
        return {"project_id": w["pid"]}
    if path.startswith("/api/workflows/"):
        return {"project_id": w["pid"]}
    if path.endswith("/email/send"):
        return {"confirm": True}
    return {}


def _guarded(r: APIRoute) -> bool:
    return r.path.startswith("/api") and access.route_policy(r.endpoint) not in (access.PUBLIC, access.LOGIN)


def _call(c, r: APIRoute, method: str, w: dict):
    url = fill(r.path, w)
    if "/docx" in r.path and method == "POST" or r.path.endswith("/documents") and method == "POST" or r.path.endswith("/audio") or r.path.endswith("/versions") and method == "POST" and "deliverables" in r.path:
        return c.request(method, url, files={"file": ("a.txt", b"x", "text/plain")})
    return c.request(method, url, json=body_for(r.path, method, w), params={"project_id": w["pid"]} if r.path == "/api/knowledge/semantic" else None)


def test_outsider_is_refused_by_every_guarded_route(client, db, world):
    """A logged-in user who is not in the project: 403/404 from every guarded route, before anything happens."""
    c = user_client(db, "outsider")
    seen, bad = 0, []
    before = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "ACCESS_DENIED"))
    for r in routes():
        if not _guarded(r):
            continue
        for method in sorted(r.methods):
            res = _call(c, r, method, world)
            seen += 1
            if res.status_code not in (403, 404):
                bad.append((method, r.path, res.status_code, res.text[:100]))
    assert bad == [] and seen > 200
    denied = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "ACCESS_DENIED")) - before
    assert denied >= seen - 2  # every refusal is in the audit log (body-less 404s from the routes' own lookups excepted)
    # and nothing changed
    assert c.get("/api/meetings").json() == [] and c.get("/api/tasks", params={"status": "ALL"}).json() == []


WRITES = {"POST", "PUT", "PATCH", "DELETE"}


@pytest.mark.parametrize("role", ["MEMBER", "DEVELOPER", "TESTER", "PL"])
def test_member_without_the_permission_gets_403(client, db, world, role):
    """Every changing route whose declared permission the role lacks answers 403 (the user sees the project, so not 404)."""
    c = user_client(db, f"r{role.lower()}")
    assert client.post(f"/api/projects/{world['pid']}/members", json={"user_id": uid(db, f"r{role.lower()}"), "project_role": role}).status_code == 201
    checked, bad = 0, []
    for r in routes():
        rule = access.route_policy(r.endpoint)
        if not r.path.startswith("/api") or rule not in access.PERMISSIONS or role in access.PERMISSIONS[rule]:
            continue
        for method in sorted(r.methods & WRITES):
            res = _call(c, r, method, world)
            checked += 1
            if res.status_code != 403:
                bad.append((method, r.path, rule, res.status_code, res.text[:100]))
    assert bad == []
    assert checked > {"MEMBER": 60, "DEVELOPER": 60, "TESTER": 50, "PL": 10}[role]


def test_admin_routes_refuse_a_project_pm(client, db, world):
    c = user_client(db, "pmuser", role="PM")
    n = 0
    for r in routes():
        if access.route_policy(r.endpoint) != access.ADMIN:
            continue
        for method in sorted(r.methods):
            res = _call(c, r, method, world)
            assert res.status_code == 403 and res.json()["detail"] == "관리자만 사용할 수 있는 기능입니다.", (method, r.path, res.status_code)
            n += 1
    assert n >= 18
    a = db.scalars(select(AuditLog).where(AuditLog.action == "ACCESS_DENIED", AuditLog.actor == "pmuser")).all()
    assert len(a) == n and all(x.detail["permission"] == "admin" for x in a)

