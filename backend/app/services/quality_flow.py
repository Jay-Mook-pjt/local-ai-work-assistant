"""Role-based workspace PHASE 7: test & defect workflow views (docs/role-workspace/PHASE0-analysis.md §11 PHASE 7).

Read-only views over the SI-I records; every change still goes through the existing APIs (record a result, register a
defect, move a defect), so their rules and permissions stay the single source of truth.

* execute_view — one test run, case by case: steps, expected result, earlier attempts, defects found, the next case to do
* retest_queue — defects RESOLVED and waiting for the tester, with what happened to the case that found them since the fix
  (a rule-based hint; the decision stays with a person holding defect.manage)
* coverage     — every counted requirement with its test state (NO_TEST / FAIL / BLOCKED / NOT_RUN / PASS) and cases
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import access
from app.models import Defect, Project, Requirement, TestCase, TestResult, TestRun, User
from app.services.si import quality

HINT_LABEL = {
    "PASSED_AFTER": "조치 후 다시 수행해 통과",
    "FAILED_AFTER": "조치 후 다시 수행했지만 실패",
    "BLOCKED_AFTER": "조치 후 다시 수행했지만 차단",
    "NOT_RETESTED": "조치 후 아직 다시 수행하지 않음",
    "NO_CASE": "테스트 케이스에서 나온 결함이 아님",
}
STATE_ORDER = {"FAIL": 0, "BLOCKED": 1, "NO_TEST": 2, "NOT_RUN": 3, "PASS": 4}


def _aware(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=UTC) if v is not None and v.tzinfo is None else v


# ---- test run execution ----------------------------------------------------------------------------------------------------------


def execute_view(db: Session, run: TestRun, user: User | None) -> dict:
    d = quality.run_detail(db, run)
    case_ids = {it["case"]["id"] for it in d["items"]}
    cases = {c.id: c for c in db.scalars(select(TestCase).where(TestCase.id.in_(case_ids)))} if case_ids else {}
    req_ids = quality.validated_requirements(db, case_ids)
    codes = {r.id: r.req_code for r in db.scalars(select(Requirement).where(Requirement.id.in_({x for v in req_ids.values() for x in v})))} if req_ids else {}
    nxt = None
    for it in d["items"]:
        c = cases.get(it["case"]["id"])
        it["case"] |= {"precondition": c.precondition if c else None, "steps": list(c.steps or []) if c else [], "expected": c.expected if c else "",
                       "requirements": sorted(codes[r] for r in req_ids.get(it["case"]["id"], []) if r in codes)}
        it["done"] = it["latest"]["executed_at"] is not None
        if nxt is None and not it["done"] and not it["case"]["deleted"] and it["case"]["status"] == "ACTIVE":
            nxt = it["case"]["id"]
    total = len(d["items"])
    done = sum(1 for it in d["items"] if it["done"])
    record = access.can(db, user, "test.record", run.project_id)
    pr = db.get(Project, run.project_id)
    return d | {
        "project": {"id": pr.id, "code": pr.project_code, "name": pr.name} if pr else None,
        "progress": {"total": total, "done": done, "rate": round(done / total, 3) if total else None},
        "next_case_id": nxt,
        "can": {"record": record and run.status != "DONE", "defect": record, "manage": access.can(db, user, "test.manage", run.project_id)},
        "closed_note": "완료된 차수라 결과를 기록할 수 없습니다. 다시 수행하려면 테스트 관리 권한자가 차수를 진행 중으로 바꿔야 합니다." if run.status == "DONE" else None,
    }


# ---- retest queue -----------------------------------------------------------------------------------------------------------------


def retest_queue(db: Session, user: User, projects: list[Project]) -> list[dict]:
    pids = [p.id for p in projects]
    if not pids:
        return []
    code = {p.id: p.project_code for p in projects}
    rows = list(db.scalars(select(Defect).where(Defect.project_id.in_(pids), Defect.deleted_at.is_(None), Defect.status == "RESOLVED")))
    names = quality._names(db, {d.assignee_user_id for d in rows})  # noqa: SLF001
    found = quality._found_in(db, {d.found_in_result_id for d in rows if d.found_in_result_id})  # noqa: SLF001
    manage = {pid: access.can(db, user, "defect.manage", pid) for pid in pids}
    runs = {r.id: r for r in db.scalars(select(TestRun).where(TestRun.project_id.in_(pids), TestRun.deleted_at.is_(None)))}
    now = datetime.now(UTC)
    out = []
    for d in rows:
        f = found.get(d.found_in_result_id or "")
        resolved = _aware(d.resolved_at)
        after = None
        if f:
            q = select(TestResult).where(TestResult.test_case_id == f["test_case_id"], TestResult.executed_at.is_not(None), TestResult.result != "NOT_RUN")
            later = [r for r in db.scalars(q) if r.test_run_id in runs and (resolved is None or _aware(r.executed_at) > resolved)]
            later.sort(key=lambda r: _aware(r.executed_at))
            after = later[-1] if later else None
        hint = "NO_CASE" if not f else "NOT_RETESTED" if after is None else {"PASS": "PASSED_AFTER", "FAIL": "FAILED_AFTER", "BLOCKED": "BLOCKED_AFTER"}[after.result]
        run = runs.get(f["run_id"]) if f else None
        item = quality.defect_out(d, names, found) | {
            "project_code": code[d.project_id],
            "waiting_days": (now - resolved).days if resolved else None,
            "hint": hint, "hint_label": HINT_LABEL[hint],
            "retest": {"result": after.result, "result_label": quality.RESULT_LABEL[after.result], "at": _aware(after.executed_at).isoformat(),
                       "run_id": after.test_run_id, "run_name": runs[after.test_run_id].name} if after else None,
            "run_open": bool(run and run.status != "DONE"),
            "execute_href": f"/quality/runs/{run.id}?case={f['test_case_id']}" if run else None,
            "can_decide": manage[d.project_id],
        }
        out.append(item)
    order = {"FAILED_AFTER": 0, "BLOCKED_AFTER": 1, "PASSED_AFTER": 2, "NOT_RETESTED": 3, "NO_CASE": 4}
    sev = {s: i for i, s in enumerate(quality.SEVERITIES)}
    out.sort(key=lambda x: (order[x["hint"]], sev.get(x["severity"], 9), x["resolved_at"] or ""))
    return out


# ---- coverage -----------------------------------------------------------------------------------------------------------------------


def coverage(db: Session, project_id: str) -> dict:
    reqs = [r for r in db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.deleted_at.is_(None)).order_by(Requirement.req_no))
            if r.status in quality.REQ_COUNTED]
    tests = quality.requirement_tests(db, project_id, {r.id for r in reqs})
    rows = []
    for r in reqs:
        t = tests.get(r.id)
        st = t["state"] if t else "NO_TEST"
        rows.append({"id": r.id, "req_code": r.req_code, "title": r.title, "status": r.status, "priority": r.priority, "state": st,
                     "state_label": quality.REQ_STATE_LABEL[st], "cases": t["cases"] if t else []})
    rows.sort(key=lambda x: (STATE_ORDER[x["state"]], x["req_code"]))
    by_state = {k: sum(1 for x in rows if x["state"] == k) for k in quality.REQ_STATE_LABEL}
    with_test = len(rows) - by_state["NO_TEST"]
    return {"counted": len(rows), "by_state": by_state, "coverage": round(with_test / len(rows), 3) if rows else None,
            "pass_rate": round(by_state["PASS"] / len(rows), 3) if rows else None, "rows": rows,
            "note": "대상은 승인 이후 상태(승인·진행 중·구현 완료·검증 완료)의 요구사항이고, 케이스 결과는 가장 최근 수행 결과입니다."}
