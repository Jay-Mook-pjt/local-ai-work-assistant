"""SI-I: test cases, test runs, test results, defects, quality view (design docs/SI-B-design.md §2-6, §4-5).

* A test case checks requirements through VALIDATES links (traceability_links) — one place, shown in the matrix.
* A run (차수) holds cases. Adding a case makes a NOT_RUN plan row (attempt 1); the first execution fills it, every
  later execution adds attempt+1, so earlier results are never overwritten. The latest attempt is the run's result.
* A case's latest result = its most recent execution in any run.
* A requirement's test state: PASS when some validating case's latest result is PASS and none is FAIL.
  Coverage = approved-or-later requirements with at least one validating case / all approved-or-later requirements.
* Defects: NEW → OPEN → IN_PROGRESS → RESOLVED → VERIFIED → CLOSED, RESOLVED/VERIFIED/CLOSED → REOPENED → IN_PROGRESS,
  NEW/OPEN → REJECTED. People decide every move; nothing here is done by AI.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (Defect, KnowledgeDocument, Project, ProjectMember, Requirement, TestCase, TestResult, TestRun, TraceabilityLink, User,
                        utcnow)
from app.services.si import SIError, ids
from app.services.si import history as hist

LEVELS = ("UNIT", "INTEGRATION", "SYSTEM", "UAT")
LEVEL_LABEL = {"UNIT": "단위", "INTEGRATION": "통합", "SYSTEM": "시스템", "UAT": "인수"}
PRIORITIES = ("HIGH", "MEDIUM", "LOW")
CASE_STATUSES = ("ACTIVE", "DEPRECATED")
RESULTS = ("PASS", "FAIL", "BLOCKED", "NOT_RUN")
RESULT_LABEL = {"PASS": "통과", "FAIL": "실패", "BLOCKED": "차단", "NOT_RUN": "미실행"}
RUN_STATUSES = ("PLANNED", "IN_PROGRESS", "DONE")
RUN_STATUS_LABEL = {"PLANNED": "계획", "IN_PROGRESS": "진행 중", "DONE": "완료"}
RUN_TRANSITIONS = {("PLANNED", "IN_PROGRESS"), ("IN_PROGRESS", "DONE"), ("DONE", "IN_PROGRESS")}
SEVERITIES = ("CRITICAL", "MAJOR", "MINOR", "TRIVIAL")
SEVERITY_LABEL = {"CRITICAL": "치명", "MAJOR": "중대", "MINOR": "경미", "TRIVIAL": "사소"}
DEFECT_STATUSES = ("NEW", "OPEN", "IN_PROGRESS", "RESOLVED", "VERIFIED", "CLOSED", "REOPENED", "REJECTED")
DEFECT_LABEL = {"NEW": "신규", "OPEN": "접수", "IN_PROGRESS": "조치 중", "RESOLVED": "조치 완료", "VERIFIED": "확인 완료", "CLOSED": "종료",
                "REOPENED": "재발생", "REJECTED": "기각"}
DEFECT_OPEN = ("NEW", "OPEN", "IN_PROGRESS", "REOPENED")  # not fixed yet
# (from, to) → (who, note required). who: "manage" = defect.manage holders; "assignee" = the assignee or a defect.manage holder
DEFECT_TRANSITIONS: dict[tuple[str, str], tuple[str, bool]] = {
    ("NEW", "OPEN"): ("manage", False),
    ("NEW", "REJECTED"): ("manage", True),
    ("OPEN", "REJECTED"): ("manage", True),
    ("OPEN", "IN_PROGRESS"): ("assignee", False),
    ("REOPENED", "IN_PROGRESS"): ("assignee", False),
    ("IN_PROGRESS", "RESOLVED"): ("assignee", True),  # what was done
    ("RESOLVED", "VERIFIED"): ("manage", False),
    ("VERIFIED", "CLOSED"): ("manage", False),
    ("RESOLVED", "REOPENED"): ("manage", True),
    ("VERIFIED", "REOPENED"): ("manage", True),
    ("CLOSED", "REOPENED"): ("manage", True),
}
REQ_COUNTED = ("APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED")
REQ_STATE_LABEL = {"PASS": "통과", "FAIL": "실패", "BLOCKED": "차단", "NOT_RUN": "미실행", "NO_TEST": "테스트 없음"}


# ---- helpers -------------------------------------------------------------------------------------------------


def _member(db: Session, project_id: str, user_id: str | None, what: str) -> None:
    if user_id and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id,
                                                                ProjectMember.left_at.is_(None))):
        raise SIError(f"{what}은(는) 프로젝트 구성원 중에서 고르세요 (구성원이 아니면 이름만 적으세요).", 422)


def _text(v: Any) -> str | None:
    return (v or "").strip() or None


def _names(db: Session, uids: set[str | None]) -> dict[str, str]:
    uids = {u for u in uids if u}
    return {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}


def _project(db: Session, project_id: str) -> None:
    if db.get(Project, project_id) is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)


# ---- test cases ----------------------------------------------------------------------------------------------

CASE_FIELDS = ("title", "precondition", "steps", "expected", "test_level", "priority", "owner_user_id", "owner_name", "status")


def get_case(db: Session, case_id: str) -> TestCase:
    c = db.get(TestCase, case_id)
    if c is None or c.deleted_at is not None:
        raise SIError("테스트 케이스를 찾을 수 없습니다.", 404)
    return c


def _clean_case(db: Session, project_id: str, values: dict[str, Any]) -> dict[str, Any]:
    v = {k: values[k] for k in CASE_FIELDS if k in values}
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("테스트 케이스 이름을 입력하세요.", 422)
    for k in ("precondition", "owner_name"):
        if k in v:
            v[k] = _text(v[k])
    if "expected" in v:
        v["expected"] = (v["expected"] or "").strip()
    if "steps" in v:
        v["steps"] = [s.strip() for s in (v["steps"] or []) if s and s.strip()] or None
    if "test_level" in v and v["test_level"] not in LEVELS:
        raise SIError(f"알 수 없는 테스트 단계입니다: {v['test_level']}", 422)
    if "priority" in v and v["priority"] not in PRIORITIES:
        raise SIError(f"알 수 없는 우선순위입니다: {v['priority']}", 422)
    if "status" in v and v["status"] not in CASE_STATUSES:
        raise SIError(f"알 수 없는 상태입니다: {v['status']}", 422)
    _member(db, project_id, v.get("owner_user_id"), "담당자")
    return v


def _check_requirements(db: Session, project_id: str, requirement_ids: list[str]) -> list[str]:
    out = []
    for rid in dict.fromkeys(requirement_ids):
        r = db.get(Requirement, rid)
        if r is None or r.deleted_at is not None or r.project_id != project_id:
            raise SIError("검증할 요구사항을 이 프로젝트에서 고르세요.", 422)
        out.append(rid)
    return out


def create_case(db: Session, project_id: str, values: dict[str, Any], *, requirement_ids: list[str] | None = None, by: str) -> TestCase:
    """The case and its VALIDATES links to the requirements it checks (confirmed: the user named them)."""
    from app.services.si import trace  # noqa: PLC0415

    _project(db, project_id)
    v = _clean_case(db, project_id, values)
    if "title" not in v:
        raise SIError("테스트 케이스 이름을 입력하세요.", 422)
    v.pop("status", None)
    reqs = _check_requirements(db, project_id, requirement_ids or [])

    def make() -> TestCase:
        n = ids.next_no(db, TestCase, TestCase.tc_no, project_id)
        c = TestCase(project_id=project_id, tc_no=n, tc_code=ids.code("TC", n), created_by=by, status="ACTIVE", **v)
        db.add(c)
        return c

    c = ids.issue(db, make)
    hist.record(db, project_id=project_id, target_type="TEST_CASE", target_id=c.id, field="title", old=None, new=c.title, by=by)
    db.commit()
    for rid in reqs:
        trace.create_link(db, project_id, source_type="TEST_CASE", source_id=c.id, relation="VALIDATES", target_type="REQUIREMENT", target_id=rid, by=by)
    return c


def update_case(db: Session, c: TestCase, values: dict[str, Any], *, by: str) -> TestCase:
    v = _clean_case(db, c.project_id, values)
    hist.record_changes(db, c, v, project_id=c.project_id, target_type="TEST_CASE", by=by)
    db.commit()
    return c


def delete_case(db: Session, c: TestCase, *, by: str) -> None:
    if db.scalar(select(TestResult.id).where(TestResult.test_case_id == c.id).limit(1)):
        raise SIError("차수에 들어간 테스트 케이스는 지울 수 없습니다. 더 쓰지 않으면 '사용 안 함'으로 바꾸세요 (결과 이력은 남습니다).", 409)
    now = utcnow()
    hist.record(db, project_id=c.project_id, target_type="TEST_CASE", target_id=c.id, field="deleted_at", old=None, new=now, by=by)
    c.deleted_at = now
    db.commit()


def validated_requirements(db: Session, case_ids: set[str]) -> dict[str, list[str]]:
    """case id → requirement ids it validates (confirmed links)."""
    out: dict[str, list[str]] = defaultdict(list)
    if not case_ids:
        return out
    for lk in db.scalars(select(TraceabilityLink).where(TraceabilityLink.source_type == "TEST_CASE", TraceabilityLink.source_id.in_(case_ids),
                                                        TraceabilityLink.relation_type == "VALIDATES", TraceabilityLink.target_type == "REQUIREMENT",
                                                        TraceabilityLink.deleted_at.is_(None), TraceabilityLink.approval_status == "CONFIRMED")):
        out[lk.source_id].append(lk.target_id)
    return out


def _live_run_ids(db: Session, project_id: str) -> set[str]:
    return set(db.scalars(select(TestRun.id).where(TestRun.project_id == project_id, TestRun.deleted_at.is_(None))))


def latest_results(db: Session, project_id: str) -> dict[str, TestResult]:
    """case id → its most recent execution (PASS / FAIL / BLOCKED) in any run that is not deleted."""
    runs = _live_run_ids(db, project_id)
    best: dict[str, TestResult] = {}
    for r in db.scalars(select(TestResult).where(TestResult.project_id == project_id, TestResult.result != "NOT_RUN", TestResult.executed_at.is_not(None))):
        if r.test_run_id not in runs:
            continue
        cur = best.get(r.test_case_id)
        if cur is None or (r.executed_at, r.created_at) > (cur.executed_at, cur.created_at):
            best[r.test_case_id] = r
    return best


def case_out(c: TestCase, names: dict[str, str], latest: TestResult | None = None, reqs: list[dict] | None = None, runs: dict[str, str] | None = None) -> dict:
    return {"id": c.id, "project_id": c.project_id, "tc_no": c.tc_no, "tc_code": c.tc_code, "title": c.title, "precondition": c.precondition,
            "steps": c.steps or [], "expected": c.expected, "test_level": c.test_level, "test_level_label": LEVEL_LABEL[c.test_level],
            "priority": c.priority, "owner_user_id": c.owner_user_id, "owner_name": c.owner_name,
            "owner": names.get(c.owner_user_id or "") or c.owner_name, "status": c.status, "created_at": c.created_at.isoformat(),
            "updated_at": c.updated_at.isoformat(),
            "latest_result": latest.result if latest else None, "latest_result_label": RESULT_LABEL[latest.result] if latest else "실행 전",
            "latest_at": latest.executed_at.isoformat() if latest and latest.executed_at else None,
            "latest_run": (runs or {}).get(latest.test_run_id) if latest else None,
            "requirements": reqs or []}


def list_cases(db: Session, project_id: str, *, q: str | None = None, include_deprecated: bool = True) -> list[dict]:
    stmt = select(TestCase).where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None))
    if not include_deprecated:
        stmt = stmt.where(TestCase.status == "ACTIVE")
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(TestCase.title.ilike(pat) | TestCase.tc_code.ilike(pat))
    cases = list(db.scalars(stmt.order_by(TestCase.tc_no)))
    latest = latest_results(db, project_id)
    links = validated_requirements(db, {c.id for c in cases})
    req_rows = {r.id: r for r in db.scalars(select(Requirement).where(Requirement.id.in_({x for v in links.values() for x in v}),
                                                                       Requirement.deleted_at.is_(None)))}
    runs = {r.id: r.name for r in db.scalars(select(TestRun).where(TestRun.project_id == project_id))}
    names = _names(db, {c.owner_user_id for c in cases})
    return [case_out(c, names, latest.get(c.id),
                     [{"id": rid, "req_code": req_rows[rid].req_code, "title": req_rows[rid].title} for rid in links.get(c.id, []) if rid in req_rows], runs)
            for c in cases]


def case_history(db: Session, c: TestCase) -> list[dict]:
    """Every execution of the case, newest first (all runs, all attempts)."""
    runs = {r.id: r for r in db.scalars(select(TestRun).where(TestRun.project_id == c.project_id))}
    rows = list(db.scalars(select(TestResult).where(TestResult.test_case_id == c.id, TestResult.executed_at.is_not(None))
                           .order_by(TestResult.executed_at.desc(), TestResult.created_at.desc())))
    names = _names(db, {r.executed_by_user_id for r in rows})
    return [result_out(r, names, runs.get(r.test_run_id)) for r in rows if r.test_run_id in runs and runs[r.test_run_id].deleted_at is None]


# ---- runs ----------------------------------------------------------------------------------------------------

RUN_FIELDS = ("name", "test_level", "planned_start", "planned_end", "owner_user_id", "owner_name")


def get_run(db: Session, run_id: str) -> TestRun:
    r = db.get(TestRun, run_id)
    if r is None or r.deleted_at is not None:
        raise SIError("테스트 차수를 찾을 수 없습니다.", 404)
    return r


def _clean_run(db: Session, project_id: str, values: dict[str, Any], current: TestRun | None = None) -> dict[str, Any]:
    v = {k: values[k] for k in RUN_FIELDS if k in values}
    if "name" in v:
        v["name"] = (v["name"] or "").strip()
        if not v["name"]:
            raise SIError("차수 이름을 입력하세요.", 422)
    if "owner_name" in v:
        v["owner_name"] = _text(v["owner_name"])
    if "test_level" in v and v["test_level"] not in LEVELS:
        raise SIError(f"알 수 없는 테스트 단계입니다: {v['test_level']}", 422)
    start = v.get("planned_start", current.planned_start if current else None)
    end = v.get("planned_end", current.planned_end if current else None)
    if start and end and end < start:
        raise SIError("종료 예정일이 시작 예정일보다 앞설 수 없습니다.", 422)
    _member(db, project_id, v.get("owner_user_id"), "담당자")
    return v


def _cases_for_run(db: Session, project_id: str, case_ids: list[str]) -> list[TestCase]:
    out = []
    for cid in dict.fromkeys(case_ids):
        c = db.get(TestCase, cid)
        if c is None or c.deleted_at is not None or c.project_id != project_id:
            raise SIError("이 프로젝트의 테스트 케이스를 고르세요.", 422)
        if c.status != "ACTIVE":
            raise SIError(f"{c.tc_code}은(는) '사용 안 함' 상태라 차수에 넣을 수 없습니다.", 422)
        out.append(c)
    return out


def create_run(db: Session, project_id: str, values: dict[str, Any], *, case_ids: list[str] | None = None, by: str) -> TestRun:
    _project(db, project_id)
    v = _clean_run(db, project_id, values)
    if "name" not in v:
        raise SIError("차수 이름을 입력하세요.", 422)
    cases = _cases_for_run(db, project_id, case_ids or [])
    run = TestRun(project_id=project_id, created_by=by, status="PLANNED", **v)
    db.add(run)
    db.flush()
    hist.record(db, project_id=project_id, target_type="TEST_RUN", target_id=run.id, field="name", old=None, new=run.name, by=by)
    for c in cases:
        db.add(TestResult(project_id=project_id, test_run_id=run.id, test_case_id=c.id, attempt=1, result="NOT_RUN"))
    db.commit()
    return run


def update_run(db: Session, run: TestRun, values: dict[str, Any], *, by: str) -> TestRun:
    v = _clean_run(db, run.project_id, values, run)
    hist.record_changes(db, run, v, project_id=run.project_id, target_type="TEST_RUN", by=by)
    db.commit()
    return run


def _executed(db: Session, run: TestRun) -> int:
    return db.scalar(select(func.count()).select_from(TestResult).where(TestResult.test_run_id == run.id, TestResult.executed_at.is_not(None))) or 0


def add_cases(db: Session, run: TestRun, case_ids: list[str], *, by: str) -> int:
    if run.status == "DONE":
        raise SIError("완료된 차수입니다. 차수를 다시 진행 중으로 바꾼 뒤 추가하세요.", 409)
    have = set(db.scalars(select(TestResult.test_case_id).where(TestResult.test_run_id == run.id)))
    added = 0
    for c in _cases_for_run(db, run.project_id, case_ids):
        if c.id in have:
            continue
        db.add(TestResult(project_id=run.project_id, test_run_id=run.id, test_case_id=c.id, attempt=1, result="NOT_RUN"))
        hist.record(db, project_id=run.project_id, target_type="TEST_RUN", target_id=run.id, field="case_added", old=None, new=c.tc_code, by=by)
        added += 1
    db.commit()
    return added


def remove_case(db: Session, run: TestRun, case_id: str, *, by: str) -> None:
    """Only a plan entry that was never executed (an executed result is history and stays)."""
    rows = list(db.scalars(select(TestResult).where(TestResult.test_run_id == run.id, TestResult.test_case_id == case_id)))
    if not rows:
        raise SIError("이 차수에 없는 테스트 케이스입니다.", 404)
    if any(r.executed_at is not None for r in rows):
        raise SIError("이미 수행한 테스트 케이스는 차수에서 뺄 수 없습니다 (결과 이력 보존).", 409)
    c = db.get(TestCase, case_id)
    hist.record(db, project_id=run.project_id, target_type="TEST_RUN", target_id=run.id, field="case_removed", old=c.tc_code if c else case_id, new=None, by=by)
    for r in rows:
        db.delete(r)
    db.commit()


def run_transition(db: Session, run: TestRun, to: str, *, by: str) -> TestRun:
    if (run.status, to) not in RUN_TRANSITIONS:
        raise SIError(f"'{RUN_STATUS_LABEL.get(run.status, run.status)}'에서 '{RUN_STATUS_LABEL.get(to, to)}'(으)로 바꿀 수 없습니다.", 409)
    hist.record(db, project_id=run.project_id, target_type="TEST_RUN", target_id=run.id, field="status", old=run.status, new=to, by=by)
    run.status = to
    db.commit()
    return run


def delete_run(db: Session, run: TestRun, *, by: str) -> None:
    if _executed(db, run):
        raise SIError("결과가 기록된 차수는 지울 수 없습니다 (결과 이력 보존).", 409)
    now = utcnow()
    hist.record(db, project_id=run.project_id, target_type="TEST_RUN", target_id=run.id, field="deleted_at", old=None, new=now, by=by)
    run.deleted_at = now
    db.commit()


def run_counts(db: Session, run_ids: set[str]) -> dict[str, dict[str, int]]:
    """run id → {PASS, FAIL, BLOCKED, NOT_RUN, total}: latest attempt of each case in the run."""
    latest: dict[tuple[str, str], TestResult] = {}
    if run_ids:
        for r in db.scalars(select(TestResult).where(TestResult.test_run_id.in_(run_ids))):
            k = (r.test_run_id, r.test_case_id)
            if k not in latest or r.attempt > latest[k].attempt:
                latest[k] = r
    out = {rid: {"PASS": 0, "FAIL": 0, "BLOCKED": 0, "NOT_RUN": 0, "total": 0} for rid in run_ids}
    for (rid, _), r in latest.items():
        out[rid][r.result] += 1
        out[rid]["total"] += 1
    return out


def run_out(run: TestRun, names: dict[str, str], counts: dict[str, int]) -> dict:
    done = counts["total"] - counts["NOT_RUN"]
    return {"id": run.id, "project_id": run.project_id, "name": run.name, "test_level": run.test_level, "test_level_label": LEVEL_LABEL[run.test_level],
            "planned_start": run.planned_start.isoformat() if run.planned_start else None,
            "planned_end": run.planned_end.isoformat() if run.planned_end else None, "status": run.status, "status_label": RUN_STATUS_LABEL[run.status],
            "owner_user_id": run.owner_user_id, "owner_name": run.owner_name, "owner": names.get(run.owner_user_id or "") or run.owner_name,
            "counts": counts, "executed_rate": round(done / counts["total"], 3) if counts["total"] else None,
            "pass_rate": round(counts["PASS"] / counts["total"], 3) if counts["total"] else None, "created_at": run.created_at.isoformat()}


def list_runs(db: Session, project_id: str) -> list[dict]:
    runs = list(db.scalars(select(TestRun).where(TestRun.project_id == project_id, TestRun.deleted_at.is_(None))
                           .order_by(TestRun.planned_start.is_(None), TestRun.planned_start, TestRun.created_at)))
    counts = run_counts(db, {r.id for r in runs})
    names = _names(db, {r.owner_user_id for r in runs})
    return [run_out(r, names, counts[r.id]) for r in runs]


def result_out(r: TestResult, names: dict[str, str], run: TestRun | None = None) -> dict:
    return {"id": r.id, "test_run_id": r.test_run_id, "run_name": run.name if run else None, "test_case_id": r.test_case_id, "attempt": r.attempt,
            "result": r.result, "result_label": RESULT_LABEL[r.result],
            "executed_by": names.get(r.executed_by_user_id or "") or r.executed_by_name, "executed_at": r.executed_at.isoformat() if r.executed_at else None,
            "note": r.note, "evidence_document_id": r.evidence_document_id}


def run_detail(db: Session, run: TestRun) -> dict:
    """The run's cases with the latest attempt, every attempt (oldest first) and the defects found in them."""
    rows = list(db.scalars(select(TestResult).where(TestResult.test_run_id == run.id).order_by(TestResult.attempt)))
    cases = {c.id: c for c in db.scalars(select(TestCase).where(TestCase.id.in_({r.test_case_id for r in rows})))}
    defects: dict[str, list[dict]] = defaultdict(list)
    for d in db.scalars(select(Defect).where(Defect.found_in_result_id.in_({r.id for r in rows}), Defect.deleted_at.is_(None))):
        defects[d.found_in_result_id].append({"id": d.id, "df_code": d.df_code, "title": d.title, "status": d.status, "status_label": DEFECT_LABEL[d.status],
                                              "severity": d.severity})
    names = _names(db, {r.executed_by_user_id for r in rows} | {run.owner_user_id})
    docs = {d.id: d.original_filename for d in db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.id.in_({r.evidence_document_id for r in rows})))}
    by_case: dict[str, list[TestResult]] = defaultdict(list)
    for r in rows:
        by_case[r.test_case_id].append(r)
    items = []
    for cid, rs in by_case.items():
        c = cases.get(cid)
        if c is None:
            continue
        attempts = [result_out(r, names, run) | {"evidence_filename": docs.get(r.evidence_document_id or ""), "defects": defects.get(r.id, [])} for r in rs]
        items.append({"case": {"id": c.id, "tc_code": c.tc_code, "title": c.title, "test_level": c.test_level, "priority": c.priority, "status": c.status,
                               "deleted": c.deleted_at is not None},
                      "latest": attempts[-1], "attempts": attempts})
    items.sort(key=lambda x: x["case"]["tc_code"])
    counts = run_counts(db, {run.id})[run.id]
    return run_out(run, names, counts) | {"items": items}


def record_result(db: Session, run: TestRun, case_id: str, *, result: str, note: str | None, evidence_document_id: str | None, user: User | None,
                  by: str, at: datetime | None = None) -> TestResult:
    """Fill the never-executed plan row, otherwise add attempt+1 (earlier attempts stay)."""
    if result not in ("PASS", "FAIL", "BLOCKED"):
        raise SIError("결과는 통과·실패·차단 중에서 고르세요.", 422)
    if run.status == "DONE":
        raise SIError("완료된 차수입니다. 다시 수행하려면 차수를 진행 중으로 바꾸세요.", 409)
    c = get_case(db, case_id)
    if c.project_id != run.project_id:
        raise SIError("이 프로젝트의 테스트 케이스를 고르세요.", 422)
    if evidence_document_id:
        doc = db.get(KnowledgeDocument, evidence_document_id)
        if doc is None or doc.project_id != run.project_id:
            raise SIError("증적 문서는 이 프로젝트의 문서에서 고르세요.", 422)
    note = _text(note)
    if result in ("FAIL", "BLOCKED") and not note:
        raise SIError("실패·차단은 내용을 적으세요 (무엇이 어떻게 달랐는지).", 422)
    last = db.scalar(select(TestResult).where(TestResult.test_run_id == run.id, TestResult.test_case_id == c.id).order_by(TestResult.attempt.desc()).limit(1))
    if last is None and c.status != "ACTIVE":
        raise SIError(f"{c.tc_code}은(는) '사용 안 함' 상태라 새로 수행할 수 없습니다.", 409)
    if last is not None and last.executed_at is None:
        row = last
    else:
        row = TestResult(project_id=run.project_id, test_run_id=run.id, test_case_id=c.id, attempt=(last.attempt + 1) if last else 1)
        db.add(row)
    row.result, row.note, row.evidence_document_id = result, note, evidence_document_id
    row.executed_at = at or utcnow()
    row.executed_by_user_id = user.id if user else None
    row.executed_by_name = (user.display_name or user.username) if user else by
    db.flush()
    hist.record(db, project_id=run.project_id, target_type="TEST_RESULT", target_id=row.id, field="result", old=None, new=result, by=by, evidence=note)
    if run.status == "PLANNED":
        hist.record(db, project_id=run.project_id, target_type="TEST_RUN", target_id=run.id, field="status", old=run.status, new="IN_PROGRESS", by=by,
                    source="SYSTEM", evidence="첫 결과 기록")
        run.status = "IN_PROGRESS"
    db.commit()
    return row


def get_result(db: Session, result_id: str) -> TestResult:
    r = db.get(TestResult, result_id)
    if r is None:
        raise SIError("테스트 결과를 찾을 수 없습니다.", 404)
    return r


def evidence_in_use(db: Session, document_id: str) -> int:
    return db.scalar(select(func.count()).select_from(TestResult).where(TestResult.evidence_document_id == document_id)) or 0


# ---- defects -------------------------------------------------------------------------------------------------

DEFECT_FIELDS = ("title", "description", "steps_to_reproduce", "severity", "priority", "assignee_user_id", "assignee_name")


def get_defect(db: Session, defect_id: str) -> Defect:
    d = db.get(Defect, defect_id)
    if d is None or d.deleted_at is not None:
        raise SIError("결함을 찾을 수 없습니다.", 404)
    return d


def _clean_defect(db: Session, project_id: str, values: dict[str, Any]) -> dict[str, Any]:
    v = {k: values[k] for k in DEFECT_FIELDS if k in values}
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("결함 제목을 입력하세요.", 422)
    if "description" in v:
        v["description"] = (v["description"] or "").strip()
    for k in ("steps_to_reproduce", "assignee_name"):
        if k in v:
            v[k] = _text(v[k])
    if "severity" in v and v["severity"] not in SEVERITIES:
        raise SIError(f"알 수 없는 심각도입니다: {v['severity']}", 422)
    if "priority" in v and v["priority"] not in PRIORITIES:
        raise SIError(f"알 수 없는 우선순위입니다: {v['priority']}", 422)
    _member(db, project_id, v.get("assignee_user_id"), "담당자")
    return v


def create_defect(db: Session, project_id: str, values: dict[str, Any], *, found_in_result_id: str | None = None, by: str) -> Defect:
    _project(db, project_id)
    v = _clean_defect(db, project_id, values)
    if "title" not in v:
        raise SIError("결함 제목을 입력하세요.", 422)
    if found_in_result_id:
        r = db.get(TestResult, found_in_result_id)
        if r is None or r.project_id != project_id or r.executed_at is None:
            raise SIError("결함을 발견한 테스트 결과를 이 프로젝트에서 고르세요.", 422)

    def make() -> Defect:
        n = ids.next_no(db, Defect, Defect.df_no, project_id)
        d = Defect(project_id=project_id, df_no=n, df_code=ids.code("DF", n), created_by=by, status="NEW", found_in_result_id=found_in_result_id, **v)
        db.add(d)
        return d

    d = ids.issue(db, make)
    hist.record(db, project_id=project_id, target_type="DEFECT", target_id=d.id, field="title", old=None, new=d.title, by=by)
    db.commit()
    return d


def update_defect(db: Session, d: Defect, values: dict[str, Any], *, by: str) -> Defect:
    if d.status in ("CLOSED", "REJECTED"):
        raise SIError("종료·기각된 결함은 고칠 수 없습니다. 다시 열려면 재발생으로 바꾸세요.", 409)
    v = _clean_defect(db, d.project_id, values)
    hist.record_changes(db, d, v, project_id=d.project_id, target_type="DEFECT", by=by)
    db.commit()
    return d


def defect_rule(frm: str, to: str) -> tuple[str, bool] | None:
    return DEFECT_TRANSITIONS.get((frm, to))


def may_move(d: Defect, to: str, *, manage: bool, user: User | None) -> bool:
    rule = defect_rule(d.status, to)
    if rule is None:
        return False
    return manage or (rule[0] == "assignee" and user is not None and d.assignee_user_id == user.id)


def defect_transition(db: Session, d: Defect, to: str, *, note: str | None, by: str) -> Defect:
    rule = defect_rule(d.status, to)
    if rule is None:
        raise SIError(f"'{DEFECT_LABEL.get(d.status, d.status)}'에서 '{DEFECT_LABEL.get(to, to)}'(으)로 바꿀 수 없습니다.", 409)
    note = _text(note)
    if rule[1] and not note:
        raise SIError("조치 내용이나 사유를 적으세요." if to == "RESOLVED" else "사유를 적으세요.", 422)
    hist.record(db, project_id=d.project_id, target_type="DEFECT", target_id=d.id, field="status", old=d.status, new=to, by=by, evidence=note)
    if to == "RESOLVED":
        d.resolved_at, d.resolution = utcnow(), note
    if to == "REOPENED":
        hist.record(db, project_id=d.project_id, target_type="DEFECT", target_id=d.id, field="reopen_count", old=d.reopen_count, new=d.reopen_count + 1, by=by)
        d.reopen_count += 1
        d.resolved_at = None
    d.status = to
    db.commit()
    return d


def delete_defect(db: Session, d: Defect, *, by: str) -> None:
    if d.status != "NEW":
        raise SIError("신규 상태의 결함만 지울 수 있습니다. 결함이 아니면 '기각'으로 바꾸세요.", 409)
    now = utcnow()
    hist.record(db, project_id=d.project_id, target_type="DEFECT", target_id=d.id, field="deleted_at", old=None, new=now, by=by)
    d.deleted_at = now
    db.commit()


def defect_out(d: Defect, names: dict[str, str], found: dict[str, dict] | None = None) -> dict:
    return {"id": d.id, "project_id": d.project_id, "df_no": d.df_no, "df_code": d.df_code, "title": d.title, "description": d.description,
            "steps_to_reproduce": d.steps_to_reproduce, "severity": d.severity, "severity_label": SEVERITY_LABEL[d.severity], "priority": d.priority,
            "status": d.status, "status_label": DEFECT_LABEL[d.status], "open": d.status in DEFECT_OPEN,
            "assignee_user_id": d.assignee_user_id, "assignee_name": d.assignee_name, "assignee": names.get(d.assignee_user_id or "") or d.assignee_name,
            "found_in_result_id": d.found_in_result_id, "found_in": (found or {}).get(d.found_in_result_id or ""),
            "resolution": d.resolution, "resolved_at": d.resolved_at.isoformat() if d.resolved_at else None, "reopen_count": d.reopen_count,
            "created_by": d.created_by, "created_at": d.created_at.isoformat(), "updated_at": d.updated_at.isoformat()}


def _found_in(db: Session, result_ids: set[str]) -> dict[str, dict]:
    if not result_ids:
        return {}
    out = {}
    rows = db.execute(select(TestResult, TestCase, TestRun).join(TestCase, TestCase.id == TestResult.test_case_id).join(TestRun, TestRun.id == TestResult.test_run_id)
                      .where(TestResult.id.in_(result_ids))).all()
    for r, c, run in rows:
        out[r.id] = {"result_id": r.id, "test_case_id": c.id, "tc_code": c.tc_code, "case_title": c.title, "run_id": run.id, "run_name": run.name,
                     "attempt": r.attempt, "result": r.result}
    return out


def list_defects(db: Session, project_ids: list[str] | None, *, status: str | None = None, severity: str | None = None, open_only: bool = False,
                 q: str | None = None) -> list[dict]:
    stmt = select(Defect).where(Defect.deleted_at.is_(None))
    if project_ids is not None:
        stmt = stmt.where(Defect.project_id.in_(project_ids))
    if status:
        stmt = stmt.where(Defect.status == status)
    if severity:
        stmt = stmt.where(Defect.severity == severity)
    if open_only:
        stmt = stmt.where(Defect.status.in_(DEFECT_OPEN))
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(Defect.title.ilike(pat) | Defect.df_code.ilike(pat))
    rows = list(db.scalars(stmt.order_by(Defect.project_id, Defect.df_no)))
    names = _names(db, {d.assignee_user_id for d in rows})
    found = _found_in(db, {d.found_in_result_id for d in rows if d.found_in_result_id})
    return [defect_out(d, names, found) for d in rows]


def defect_single(db: Session, d: Defect) -> dict:
    return defect_out(d, _names(db, {d.assignee_user_id}), _found_in(db, {d.found_in_result_id} if d.found_in_result_id else set()))


# ---- requirement verification · quality view -------------------------------------------------------------------


def _req_state(results: list[str | None]) -> str:
    if not results:
        return "NO_TEST"
    if "FAIL" in results:
        return "FAIL"
    if "PASS" in results:
        return "PASS"
    if "BLOCKED" in results:
        return "BLOCKED"
    return "NOT_RUN"


def requirement_tests(db: Session, project_id: str, requirement_ids: set[str] | None = None) -> dict[str, dict]:
    """requirement id → {state, cases: [{id, tc_code, title, latest_result, run_name}]} over active validating cases."""
    q = select(TraceabilityLink).where(TraceabilityLink.project_id == project_id, TraceabilityLink.source_type == "TEST_CASE",
                                       TraceabilityLink.relation_type == "VALIDATES", TraceabilityLink.target_type == "REQUIREMENT",
                                       TraceabilityLink.deleted_at.is_(None), TraceabilityLink.approval_status == "CONFIRMED")
    if requirement_ids is not None:
        q = q.where(TraceabilityLink.target_id.in_(requirement_ids))
    links = list(db.scalars(q))
    cases = {c.id: c for c in db.scalars(select(TestCase).where(TestCase.id.in_({lk.source_id for lk in links}), TestCase.project_id == project_id,
                                                                 TestCase.deleted_at.is_(None), TestCase.status == "ACTIVE"))}
    latest = latest_results(db, project_id)
    runs = {r.id: r.name for r in db.scalars(select(TestRun).where(TestRun.project_id == project_id))}
    per: dict[str, list[dict]] = defaultdict(list)
    for lk in links:
        c = cases.get(lk.source_id)
        if c is None:
            continue
        lr = latest.get(c.id)
        per[lk.target_id].append({"id": c.id, "tc_code": c.tc_code, "title": c.title, "latest_result": lr.result if lr else None,
                                  "latest_result_label": RESULT_LABEL[lr.result] if lr else "실행 전", "run_name": runs.get(lr.test_run_id) if lr else None})
    out = {}
    for rid, cs in per.items():
        cs.sort(key=lambda x: x["tc_code"])
        st = _req_state([c["latest_result"] for c in cs])
        out[rid] = {"state": st, "state_label": REQ_STATE_LABEL[st], "cases": cs}
    return out


def verification(db: Session, r: Requirement) -> dict:
    t = requirement_tests(db, r.project_id, {r.id}).get(r.id) or {"state": "NO_TEST", "state_label": REQ_STATE_LABEL["NO_TEST"], "cases": []}
    return t | {"passed": t["state"] == "PASS"}


def summary(db: Session, project_id: str, today: date | None = None) -> dict:
    reqs = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.deleted_at.is_(None)).order_by(Requirement.req_no)))
    counted = [r for r in reqs if r.status in REQ_COUNTED]
    tests = requirement_tests(db, project_id)
    st = {r.id: tests.get(r.id, {}).get("state", "NO_TEST") for r in counted}
    with_test = [r for r in counted if st[r.id] != "NO_TEST"]
    passed = [r for r in counted if st[r.id] == "PASS"]

    def req_row(r: Requirement) -> dict:
        t = tests.get(r.id)
        return {"id": r.id, "req_code": r.req_code, "title": r.title, "status": r.status, "state": st.get(r.id, "NO_TEST"),
                "state_label": REQ_STATE_LABEL[st.get(r.id, "NO_TEST")], "cases": t["cases"] if t else []}

    cases = list(db.scalars(select(TestCase).where(TestCase.project_id == project_id, TestCase.deleted_at.is_(None), TestCase.status == "ACTIVE")))
    latest = latest_results(db, project_id)
    by_result = {k: 0 for k in ("PASS", "FAIL", "BLOCKED")} | {"NONE": 0}
    for c in cases:
        by_result[latest[c.id].result if c.id in latest else "NONE"] += 1
    # cases that failed more than once (any runs / attempts) — a sign of a recurring defect
    fails = defaultdict(int)
    live_runs = _live_run_ids(db, project_id)
    for cid, run_id in db.execute(select(TestResult.test_case_id, TestResult.test_run_id).where(TestResult.project_id == project_id,
                                                                                                 TestResult.result == "FAIL")).all():
        if run_id in live_runs:
            fails[cid] += 1
    case_rows = {c.id: c for c in db.scalars(select(TestCase).where(TestCase.id.in_(set(fails))))}
    repeated_fail = sorted(({"id": cid, "tc_code": case_rows[cid].tc_code, "title": case_rows[cid].title, "fail_count": n,
                             "latest_result": latest[cid].result if cid in latest else None}
                            for cid, n in fails.items() if n >= 2 and cid in case_rows and case_rows[cid].deleted_at is None),
                           key=lambda x: (-x["fail_count"], x["tc_code"]))
    defects = list(db.scalars(select(Defect).where(Defect.project_id == project_id, Defect.deleted_at.is_(None))))
    open_d = [d for d in defects if d.status in DEFECT_OPEN]
    names = _names(db, {d.assignee_user_id for d in defects})
    reopened = [defect_out(d, names) for d in sorted(defects, key=lambda d: (-d.reopen_count, d.df_no)) if d.reopen_count >= 1]
    pct = lambda a, b: round(len(a) / len(b), 3) if b else None  # noqa: E731
    return {
        "requirements": {"total": len(reqs), "counted": len(counted), "with_test": len(with_test), "coverage": pct(with_test, counted),
                         "passed": len(passed), "pass_rate": pct(passed, counted),
                         "by_state": {k: sum(1 for r in counted if st[r.id] == k) for k in REQ_STATE_LABEL}},
        "unverified": [req_row(r) for r in counted if st[r.id] != "PASS"],
        "regressions": [req_row(r) for r in counted if r.status == "VERIFIED" and st[r.id] == "FAIL"],
        "ready_to_verify": [req_row(r) for r in counted if r.status == "IMPLEMENTED" and st[r.id] == "PASS"],
        "cases": {"active": len(cases), "by_latest": by_result},
        "runs": list_runs(db, project_id),
        "defects": {"total": len(defects), "open": len(open_d),
                    "open_by_severity": {s: sum(1 for d in open_d if d.severity == s) for s in SEVERITIES},
                    "by_status": {s: sum(1 for d in defects if d.status == s) for s in DEFECT_STATUSES},
                    "reopened": reopened, "critical_open": [defect_out(d, names) for d in open_d if d.severity == "CRITICAL"]},
        "repeated_fail_cases": repeated_fail,
        "note": "커버리지 = 검증 테스트 케이스가 연결된 요구사항 / 승인 이후 상태(승인·진행 중·구현 완료·검증 완료) 요구사항. "
                "테스트 케이스의 결과는 가장 최근 수행 결과입니다.",
    }


def portfolio_row(db: Session, project_id: str) -> dict:
    s = summary(db, project_id)
    return {"coverage": s["requirements"]["coverage"], "pass_rate": s["requirements"]["pass_rate"], "counted": s["requirements"]["counted"],
            "open_defects": s["defects"]["open"], "critical_open": s["defects"]["open_by_severity"]["CRITICAL"], "cases": s["cases"]["active"]}
