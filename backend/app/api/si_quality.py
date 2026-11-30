"""SI-I API: test cases, test runs and results, defects, quality view.

Permissions: test.manage (PM·PL·TESTER) keeps cases and runs; anyone in the project records results and registers
defects (test.record); defect.manage (PM·PL·TESTER) triages, verifies, closes and reopens defects; the assignee
works on their own defect (start, resolve)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import EntityHistory, TestRun
from app.services.si import SIError, quality, trace

router = APIRouter(tags=["quality"])
Hex = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
HexId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Level = Literal["UNIT", "INTEGRATION", "SYSTEM", "UAT"]
Priority = Literal["HIGH", "MEDIUM", "LOW"]
Severity = Literal["CRITICAL", "MAJOR", "MINOR", "TRIVIAL"]
DefectStatus = Literal["NEW", "OPEN", "IN_PROGRESS", "RESOLVED", "VERIFIED", "CLOSED", "REOPENED", "REJECTED"]


def _err(exc: SIError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _history(db, target_type: str, oid: str) -> list[dict]:
    rows = db.scalars(select(EntityHistory).where(EntityHistory.target_type == target_type, EntityHistory.target_id == oid)
                      .order_by(EntityHistory.at.desc()).limit(300))
    return [{"id": h.id, "field": h.field, "old_value": h.old_value, "new_value": h.new_value, "changed_by": h.changed_by, "source": h.source,
             "evidence": h.evidence, "at": h.at.isoformat()} for h in rows]


def _values(body: BaseModel, *, keep_none: tuple[str, ...] = ()) -> dict:
    v = body.model_dump(exclude_unset=True)
    for k in list(v):
        if v[k] is None and k not in keep_none:
            v.pop(k)
    return v


# ---- test cases -----------------------------------------------------------------------------------------------


class CaseFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    precondition: str | None = Field(default=None, max_length=5000)
    steps: list[Annotated[str, Field(max_length=1000)]] | None = Field(default=None, max_length=50)
    expected: str | None = Field(default=None, max_length=5000)
    test_level: Level | None = None
    priority: Priority | None = None
    owner_user_id: HexId | None = None
    owner_name: str | None = Field(default=None, max_length=200)


class CaseIn(CaseFields):
    title: str = Field(min_length=1, max_length=300)
    requirement_ids: list[HexId] = Field(default_factory=list, max_length=50)


class CasePatch(CaseFields):
    status: Literal["ACTIVE", "DEPRECATED"] | None = None


CASE_NULLABLE = ("precondition", "steps", "owner_user_id", "owner_name")


def _case(db, request: Request, cid: str, perm: str = "project.view"):
    try:
        c = quality.get_case(db, cid)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, c.project_id)
    return c


def _case_single(db, c) -> dict:
    return next(x for x in quality.list_cases(db, c.project_id) if x["id"] == c.id)


@router.get("/api/projects/{project_id}/test-cases")
@access.policy("project.view")
def project_cases(project_id: Hex, db: DB, q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    return quality.list_cases(db, project_id, q=q)


@router.post("/api/projects/{project_id}/test-cases", status_code=201)
@access.policy("test.manage")
def post_case(project_id: Hex, body: CaseIn, db: DB, request: Request) -> dict:
    access.require(db, request, "test.manage", project_id)
    v = _values(body)
    reqs = v.pop("requirement_ids", [])
    try:
        c = quality.create_case(db, project_id, v, requirement_ids=reqs, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_CASE_CREATE", target_type="test_case", target_id=c.id, project_id=project_id,
                  detail={"tc_code": c.tc_code, "requirements": len(reqs)})
    return _case_single(db, c)


@router.get("/api/test-cases/{cid}")
@access.policy("project.view")
def get_case(cid: Hex, db: DB, request: Request) -> dict:
    c = _case(db, request, cid)
    u = current_user(request)
    try:
        links = trace.links_of(db, c.project_id, "TEST_CASE", c.id)
    except SIError:
        links = None
    manage = access.can(db, u, "test.manage", c.project_id)
    return _case_single(db, c) | {"executions": quality.case_history(db, c), "links": links, "history": _history(db, "TEST_CASE", c.id),
                                  "can": {"edit": manage, "delete": manage}}


@router.patch("/api/test-cases/{cid}")
@access.policy("test.manage")
def patch_case(cid: Hex, body: CasePatch, db: DB, request: Request) -> dict:
    c = _case(db, request, cid, "test.manage")
    v = _values(body, keep_none=CASE_NULLABLE)
    try:
        quality.update_case(db, c, v, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_CASE_UPDATE", target_type="test_case", target_id=c.id, project_id=c.project_id, detail={"fields": sorted(v)})
    return _case_single(db, c)


@router.delete("/api/test-cases/{cid}", status_code=204)
@access.policy("test.manage")
def delete_case(cid: Hex, db: DB, request: Request) -> None:
    c = _case(db, request, cid, "test.manage")
    try:
        quality.delete_case(db, c, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_CASE_DELETE", target_type="test_case", target_id=c.id, project_id=c.project_id, detail={"tc_code": c.tc_code})


# ---- test runs · results -----------------------------------------------------------------------------------------


class RunFields(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    test_level: Level | None = None
    planned_start: date | None = None
    planned_end: date | None = None
    owner_user_id: HexId | None = None
    owner_name: str | None = Field(default=None, max_length=200)


class RunIn(RunFields):
    name: str = Field(min_length=1, max_length=200)
    case_ids: list[HexId] = Field(default_factory=list, max_length=500)


RUN_NULLABLE = ("planned_start", "planned_end", "owner_user_id", "owner_name")


class CasesIn(BaseModel):
    case_ids: list[HexId] = Field(min_length=1, max_length=500)


class RunTransitionIn(BaseModel):
    to: Literal["PLANNED", "IN_PROGRESS", "DONE"]


class ResultIn(BaseModel):
    test_case_id: HexId
    result: Literal["PASS", "FAIL", "BLOCKED"]
    note: str | None = Field(default=None, max_length=5000)
    evidence_document_id: HexId | None = None


def _run(db, request: Request, rid: str, perm: str = "project.view") -> TestRun:
    try:
        r = quality.get_run(db, rid)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, r.project_id)
    return r


def _run_detail(db, request: Request, run: TestRun) -> dict:
    u = current_user(request)
    manage = access.can(db, u, "test.manage", run.project_id)
    return quality.run_detail(db, run) | {
        "can": {"edit": manage, "record": access.can(db, u, "test.record", run.project_id) and run.status != "DONE",
                "delete": manage and not quality._executed(db, run),  # noqa: SLF001
                "transitions": [to for (frm, to) in sorted(quality.RUN_TRANSITIONS) if frm == run.status] if manage else []},
        "history": _history(db, "TEST_RUN", run.id),
    }


@router.get("/api/projects/{project_id}/test-runs")
@access.policy("project.view")
def project_runs(project_id: Hex, db: DB) -> list[dict]:
    return quality.list_runs(db, project_id)


@router.post("/api/projects/{project_id}/test-runs", status_code=201)
@access.policy("test.manage")
def post_run(project_id: Hex, body: RunIn, db: DB, request: Request) -> dict:
    access.require(db, request, "test.manage", project_id)
    v = _values(body)
    cases = v.pop("case_ids", [])
    try:
        run = quality.create_run(db, project_id, v, case_ids=cases, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_CREATE", target_type="test_run", target_id=run.id, project_id=project_id, detail={"name": run.name, "cases": len(cases)})
    return _run_detail(db, request, run)


@router.get("/api/test-runs/{rid}")
@access.policy("project.view")
def get_run(rid: Hex, db: DB, request: Request) -> dict:
    return _run_detail(db, request, _run(db, request, rid))


@router.patch("/api/test-runs/{rid}")
@access.policy("test.manage")
def patch_run(rid: Hex, body: RunFields, db: DB, request: Request) -> dict:
    run = _run(db, request, rid, "test.manage")
    v = _values(body, keep_none=RUN_NULLABLE)
    try:
        quality.update_run(db, run, v, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_UPDATE", target_type="test_run", target_id=run.id, project_id=run.project_id, detail={"fields": sorted(v)})
    return _run_detail(db, request, run)


@router.post("/api/test-runs/{rid}/cases")
@access.policy("test.manage")
def add_run_cases(rid: Hex, body: CasesIn, db: DB, request: Request) -> dict:
    run = _run(db, request, rid, "test.manage")
    try:
        n = quality.add_cases(db, run, body.case_ids, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_CASES_ADD", target_type="test_run", target_id=run.id, project_id=run.project_id, detail={"added": n})
    return _run_detail(db, request, run)


@router.delete("/api/test-runs/{rid}/cases/{cid}")
@access.policy("test.manage")
def remove_run_case(rid: Hex, cid: Hex, db: DB, request: Request) -> dict:
    run = _run(db, request, rid, "test.manage")
    try:
        quality.remove_case(db, run, cid, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_CASE_REMOVE", target_type="test_run", target_id=run.id, project_id=run.project_id, detail={"test_case_id": cid})
    return _run_detail(db, request, run)


@router.post("/api/test-runs/{rid}/transition")
@access.policy("test.manage")
def run_transition(rid: Hex, body: RunTransitionIn, db: DB, request: Request) -> dict:
    run = _run(db, request, rid, "test.manage")
    old = run.status
    try:
        quality.run_transition(db, run, body.to, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_STATUS", target_type="test_run", target_id=run.id, project_id=run.project_id, detail={"from": old, "to": body.to})
    return _run_detail(db, request, run)


@router.delete("/api/test-runs/{rid}", status_code=204)
@access.policy("test.manage")
def delete_run(rid: Hex, db: DB, request: Request) -> None:
    run = _run(db, request, rid, "test.manage")
    try:
        quality.delete_run(db, run, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RUN_DELETE", target_type="test_run", target_id=run.id, project_id=run.project_id, detail={"name": run.name})


@router.post("/api/test-runs/{rid}/results", status_code=201)
@access.policy("test.record")
def post_result(rid: Hex, body: ResultIn, db: DB, request: Request) -> dict:
    run = _run(db, request, rid, "test.record")
    try:
        r = quality.record_result(db, run, body.test_case_id, result=body.result, note=body.note, evidence_document_id=body.evidence_document_id,
                                  user=current_user(request), by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "TEST_RESULT_RECORD", target_type="test_result", target_id=r.id, project_id=run.project_id,
                  detail={"test_case_id": r.test_case_id, "attempt": r.attempt, "result": r.result})
    return _run_detail(db, request, run) | {"recorded": quality.result_out(r, {}, run)}


# ---- defects ----------------------------------------------------------------------------------------------------


class DefectFields(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=10000)
    steps_to_reproduce: str | None = Field(default=None, max_length=10000)
    severity: Severity | None = None
    priority: Priority | None = None
    assignee_user_id: HexId | None = None
    assignee_name: str | None = Field(default=None, max_length=200)


class DefectIn(DefectFields):
    title: str = Field(min_length=1, max_length=300)
    found_in_result_id: HexId | None = None


DEFECT_NULLABLE = ("steps_to_reproduce", "assignee_user_id", "assignee_name")


class DefectTransitionIn(BaseModel):
    to: DefectStatus
    note: str | None = Field(default=None, max_length=5000)


def _defect(db, request: Request, did: str, perm: str = "project.view"):
    try:
        d = quality.get_defect(db, did)
    except SIError as exc:
        raise _err(exc) from exc
    access.require(db, request, perm, d.project_id)
    return d


def _may_edit_defect(db, request: Request, d) -> bool:
    u = current_user(request)
    return access.can(db, u, "defect.manage", d.project_id) or (u is not None and d.assignee_user_id == u.id)


@router.get("/api/projects/{project_id}/defects")
@access.policy("project.view")
def project_defects(project_id: Hex, db: DB, status: DefectStatus | None = None, severity: Severity | None = None, open_only: bool = False,
                    q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    return quality.list_defects(db, [project_id], status=status, severity=severity, open_only=open_only, q=q)


@router.get("/api/defects")
@access.policy("login")
def all_defects(db: DB, request: Request, status: DefectStatus | None = None, severity: Severity | None = None, open_only: bool = False,
                q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
    vis = access.visible_project_ids(db, current_user(request))
    return quality.list_defects(db, None if vis is None else sorted(vis), status=status, severity=severity, open_only=open_only, q=q)


@router.post("/api/projects/{project_id}/defects", status_code=201)
@access.policy("test.record")
def post_defect(project_id: Hex, body: DefectIn, db: DB, request: Request) -> dict:
    access.require(db, request, "test.record", project_id)
    v = _values(body)
    found = v.pop("found_in_result_id", None)
    try:
        d = quality.create_defect(db, project_id, v, found_in_result_id=found, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DEFECT_CREATE", target_type="defect", target_id=d.id, project_id=project_id,
                  detail={"df_code": d.df_code, "severity": d.severity, "found_in_result_id": found})
    return quality.defect_single(db, d)


@router.get("/api/defects/{did}")
@access.policy("project.view")
def get_defect(did: Hex, db: DB, request: Request) -> dict:
    d = _defect(db, request, did)
    u = current_user(request)
    manage = access.can(db, u, "defect.manage", d.project_id)
    moves = [{"to": to, "label": quality.DEFECT_LABEL[to], "note_required": note} for (frm, to), (_, note) in quality.DEFECT_TRANSITIONS.items()
             if frm == d.status and quality.may_move(d, to, manage=manage, user=u)]
    try:
        links = trace.links_of(db, d.project_id, "DEFECT", d.id)
    except SIError:
        links = None
    return quality.defect_single(db, d) | {
        "transitions": moves, "links": links, "history": _history(db, "DEFECT", d.id),
        "can": {"edit": _may_edit_defect(db, request, d) and d.status not in ("CLOSED", "REJECTED"), "delete": manage and d.status == "NEW"},
    }


@router.patch("/api/defects/{did}")
@access.policy("defect.manage")
def patch_defect(did: Hex, body: DefectFields, db: DB, request: Request) -> dict:
    d = _defect(db, request, did)
    if not _may_edit_defect(db, request, d):
        access.require(db, request, "defect.manage", d.project_id)
    v = _values(body, keep_none=DEFECT_NULLABLE)
    try:
        quality.update_defect(db, d, v, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DEFECT_UPDATE", target_type="defect", target_id=d.id, project_id=d.project_id, detail={"fields": sorted(v)})
    return quality.defect_single(db, d)


@router.post("/api/defects/{did}/transition")
@access.policy("defect.manage")
def defect_transition(did: Hex, body: DefectTransitionIn, db: DB, request: Request) -> dict:
    d = _defect(db, request, did)
    u = current_user(request)
    if quality.defect_rule(d.status, body.to) is not None and not quality.may_move(d, body.to, manage=access.can(db, u, "defect.manage", d.project_id), user=u):
        access.require(db, request, "defect.manage", d.project_id)
    old = d.status
    try:
        quality.defect_transition(db, d, body.to, note=body.note, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DEFECT_STATUS", target_type="defect", target_id=d.id, project_id=d.project_id,
                  detail={"from": old, "to": body.to, "note": body.note})
    return quality.defect_single(db, d)


@router.delete("/api/defects/{did}", status_code=204)
@access.policy("defect.manage")
def delete_defect(did: Hex, db: DB, request: Request) -> None:
    d = _defect(db, request, did, "defect.manage")
    try:
        quality.delete_defect(db, d, by=actor(request))
    except SIError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "DEFECT_DELETE", target_type="defect", target_id=d.id, project_id=d.project_id, detail={"df_code": d.df_code})


# ---- quality view -----------------------------------------------------------------------------------------------


@router.get("/api/projects/{project_id}/quality")
@access.policy("project.view")
def project_quality(project_id: Hex, db: DB) -> dict:
    return quality.summary(db, project_id)


@router.get("/api/quality")
@access.policy("login")
def all_quality(db: DB, request: Request) -> list[dict]:
    """One row per visible project that is not closed: coverage, pass rate, open defects."""
    from app.models import Project  # noqa: PLC0415

    vis = access.visible_project_ids(db, current_user(request))
    q = select(Project).where(Project.status != "ARCHIVED")
    if vis is not None:
        q = q.where(Project.id.in_(sorted(vis)))
    return [{"id": p.id, "name": p.name, "project_code": p.project_code, "status": p.status} | quality.portfolio_row(db, p.id)
            for p in db.scalars(q.order_by(Project.name))]
