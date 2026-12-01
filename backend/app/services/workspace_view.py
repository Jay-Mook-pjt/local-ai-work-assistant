"""Role-based workspace PHASE 3: the PL, developer and QA dashboards (docs/role-workspace/PHASE0-analysis.md §7).

Read-only views over records that already exist (WBS, defects, test runs/results, deliverables, requirements,
traceability links, meeting tasks, decisions). Nothing is generated: a number is a count of rows, and an empty list
stays empty. The PM dashboard is the existing GET /api/dashboard.

Scope: the projects the user can see (access.visible_project_ids), not archived, optionally one of them.
"Mine": WBS / defects by assignee_user_id, test runs by owner_user_id, deliverables by reviewer / approver,
meeting tasks by name (display name or user name — the rule of api.tasks until PHASE 4 links them to accounts).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import access
from app.models import (ActionItem, ActionItemHistory, Defect, Deliverable, EntityHistory, Meeting, Project, ProjectDecision, ProjectMember, Requirement, TestRun,
                        TraceabilityLink, User, WbsItem)
from app.services.si import quality, wbs
from app.services import task as T
from app.services.task import CLOSED as TASK_CLOSED
from app.services.task import accounts

SEVERITY_ORDER = {s: i for i, s in enumerate(quality.SEVERITIES)}
WBS_LABEL = {"NOT_STARTED": "시작 전", "IN_PROGRESS": "진행 중", "DONE": "완료", "ON_HOLD": "보류", "CANCELLED": "취소"}


class ScopeError(Exception):
    pass


def scope(db: Session, user: User | None, project_id: str | None) -> list[Project]:
    vis = access.visible_project_ids(db, user)
    q = select(Project).where(Project.status != "ARCHIVED")
    if vis is not None:
        q = q.where(Project.id.in_(sorted(vis)))
    if project_id:
        if vis is not None and project_id not in vis:
            raise ScopeError("프로젝트를 찾을 수 없습니다.")
        q = q.where(Project.id == project_id)
    return list(db.scalars(q.order_by(Project.name)))


def _week_end(today: date) -> date:
    return today + timedelta(days=6 - today.weekday())  # Sunday


def _p(pr: Project) -> dict:
    return {"id": pr.id, "code": pr.project_code, "name": pr.name}


def _ts(v: datetime | None) -> str | None:
    return v.isoformat() if v else None


def _open_wbs(db: Session, pids: list[str]):
    return select(WbsItem).where(WbsItem.project_id.in_(pids), WbsItem.deleted_at.is_(None), WbsItem.kind == "TASK", WbsItem.status.not_in(wbs.CLOSED))


def _open_defects(db: Session, pids: list[str]):
    return select(Defect).where(Defect.project_id.in_(pids), Defect.deleted_at.is_(None), Defect.status.in_(quality.DEFECT_OPEN))


# ---- my work: one list over WBS items, meeting tasks, defects and test runs (PHASE 4) -------------------------------------

TASK_LABEL = {"TODO": "할 일", "IN_PROGRESS": "진행 중", "BLOCKED": "보류", "COMPLETED": "완료", "CANCELLED": "취소"}
# board columns: 대기 · 진행 중 · 확인 대기 · 완료
COLUMN_OF = {
    "WBS": {"NOT_STARTED": "TODO", "ON_HOLD": "TODO", "IN_PROGRESS": "IN_PROGRESS", "DONE": "DONE", "CANCELLED": "DONE"},
    "TASK": {"TODO": "TODO", "BLOCKED": "TODO", "IN_PROGRESS": "IN_PROGRESS", "COMPLETED": "DONE", "CANCELLED": "DONE"},
    "DEFECT": {"NEW": "TODO", "OPEN": "TODO", "REOPENED": "TODO", "IN_PROGRESS": "IN_PROGRESS", "RESOLVED": "REVIEW", "VERIFIED": "DONE", "CLOSED": "DONE",
               "REJECTED": "DONE"},
    "TEST": {"PLANNED": "TODO", "IN_PROGRESS": "IN_PROGRESS", "DONE": "DONE"},
}
WBS_MOVES = ("NOT_STARTED", "IN_PROGRESS", "ON_HOLD", "DONE")
TASK_MOVES = ("TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED")
DONE_WINDOW = 30  # days a finished item stays in "완료"


def detail_href(kind: str, oid: str) -> str:
    """PHASE 5: the work item's own screen (WBS | TASK | DEFECT | TEST)."""
    return f"/me/tasks/{kind}/{oid}"


def source_href(kind: str, project_id: str | None) -> str:
    """The screen the record is managed on."""
    if kind == "WBS":
        return f"/projects/{project_id}?tab=wbs"
    if kind == "TASK":
        return f"/tasks?project={project_id}"
    return f"/projects/{project_id}?tab=quality"


def wbs_moves(w: WbsItem) -> list[dict]:
    return [{"to": s, "label": WBS_LABEL[s]} for s in WBS_MOVES if s != w.status] if w.status not in wbs.CLOSED else []


def task_moves(shown: str) -> list[dict]:
    return [{"to": s, "label": TASK_LABEL[s]} for s in TASK_MOVES if s != shown] if shown not in ("COMPLETED", "CANCELLED") else []


def defect_moves(d: Defect, user: User, *, manage: bool) -> list[dict]:
    return [{"to": to, "label": quality.DEFECT_LABEL[to], "note": note} for (frm, to), (_, note) in quality.DEFECT_TRANSITIONS.items()
            if frm == d.status and quality.may_move(d, to, manage=manage, user=user)]


def my_items(db: Session, user: User, projects: list[Project], today: date, *, include_done: bool = False) -> list[dict]:
    """Everything assigned to the user in these projects. Each item says which status changes the user may make here
    (`moves`), so the list / board offers only what the existing APIs will accept."""
    pids = [p.id for p in projects]
    if not pids:
        return []
    code = {p.id: p.project_code for p in projects}
    since = datetime.now(UTC) - timedelta(days=DONE_WINDOW)
    items: list[dict] = []

    q = select(WbsItem).where(WbsItem.project_id.in_(pids), WbsItem.deleted_at.is_(None), WbsItem.kind == "TASK", WbsItem.assignee_user_id == user.id)
    q = q.where(or_(WbsItem.status.not_in(wbs.CLOSED), WbsItem.updated_at >= since)) if include_done else q.where(WbsItem.status.not_in(wbs.CLOSED))
    for w in db.scalars(q):
        items.append({"kind": "WBS", "id": w.id, "title": w.title, "project_id": w.project_id, "project_code": code[w.project_id], "status": w.status,
                      "status_label": WBS_LABEL.get(w.status, w.status), "start": w.planned_start.isoformat() if w.planned_start else None,
                      "due": w.planned_end.isoformat() if w.planned_end else None, "progress": w.progress, "priority": None,
                      "moves": wbs_moves(w), "href": detail_href("WBS", w.id), "source_href": source_href("WBS", w.project_id)})

    manage = {pid: access.can(db, user, "defect.manage", pid) for pid in pids}
    q = select(Defect).where(Defect.project_id.in_(pids), Defect.deleted_at.is_(None), Defect.assignee_user_id == user.id)
    q = q.where(or_(Defect.status.in_(quality.DEFECT_OPEN + ("RESOLVED",)), Defect.updated_at >= since)) if include_done else q.where(Defect.status.in_(quality.DEFECT_OPEN + ("RESOLVED",)))
    for d in db.scalars(q):
        moves = defect_moves(d, user, manage=manage[d.project_id])
        items.append({"kind": "DEFECT", "id": d.id, "title": f"{d.df_code} {d.title}", "project_id": d.project_id, "project_code": code[d.project_id],
                      "status": d.status, "status_label": quality.DEFECT_LABEL.get(d.status, d.status), "severity": d.severity,
                      "severity_label": quality.SEVERITY_LABEL.get(d.severity, d.severity), "priority": d.priority, "start": None, "due": None, "moves": moves,
                      "href": detail_href("DEFECT", d.id), "source_href": source_href("DEFECT", d.project_id)})

    q = select(ActionItem).where(ActionItem.project_id.in_(pids))
    q = q.where(or_(ActionItem.status.not_in(TASK_CLOSED), ActionItem.updated_at >= since)) if include_done else q.where(ActionItem.status.not_in(TASK_CLOSED))
    tasks = list(db.scalars(q))
    links = accounts.resolve(db, tasks)
    for t in tasks:
        uid, how = links[t.id]
        if uid != user.id:
            continue
        shown = T.display_status(t.status)
        items.append({"kind": "TASK", "id": t.id, "title": t.task, "project_id": t.project_id, "project_code": code.get(t.project_id or "", ""),
                      "status": shown, "status_label": TASK_LABEL.get(shown, shown), "start": t.start_date.isoformat() if t.start_date else None,
                      "due": t.due_date.isoformat() if t.due_date else None, "priority": t.priority, "by_name": how == accounts.NAME,
                      "moves": task_moves(shown), "href": detail_href("TASK", t.id), "source_href": source_href("TASK", t.project_id)})

    q = select(TestRun).where(TestRun.project_id.in_(pids), TestRun.deleted_at.is_(None), TestRun.owner_user_id == user.id)
    q = q.where(or_(TestRun.status != "DONE", TestRun.created_at >= since)) if include_done else q.where(TestRun.status != "DONE")
    for r in db.scalars(q):
        items.append({"kind": "TEST", "id": r.id, "title": r.name, "project_id": r.project_id, "project_code": code[r.project_id], "status": r.status,
                      "status_label": quality.RUN_STATUS_LABEL[r.status], "start": r.planned_start.isoformat() if r.planned_start else None,
                      "due": r.planned_end.isoformat() if r.planned_end else None, "priority": None, "moves": [], "href": detail_href("TEST", r.id),
                      "source_href": source_href("TEST", r.project_id)})

    for it in items:
        it["column"] = COLUMN_OF[it["kind"]].get(it["status"], "TODO")
        it["overdue"] = bool(it["due"] and it["due"] < today.isoformat() and it["column"] != "DONE")
    items.sort(key=lambda i: (i["column"] == "DONE", not i["overdue"], i["due"] is None, i["due"] or "", SEVERITY_ORDER.get(i.get("severity") or "", 9), i["title"]))
    return items


FIELD_KO = {"status": "상태", "progress": "진척률", "assignee": "담당자", "assignee_user_id": "담당 계정", "assignee_name": "담당자", "due_date": "마감일",
            "start_date": "시작일", "priority": "우선순위", "blocked_reason": "보류 사유", "planned_start": "계획 시작", "planned_end": "계획 종료",
            "actual_start": "실적 시작", "actual_end": "실적 종료", "title": "제목", "task": "업무 내용", "deadline": "기한(발언)", "severity": "심각도",
            # PHASE 5 (work item timeline)
            "predecessor": "선행 작업", "parent_id": "상위 작업", "deleted_at": "삭제", "description": "설명", "name": "이름", "resolution": "조치 내용",
            "reopen_count": "다시 열린 횟수", "case_added": "케이스 추가", "case_removed": "케이스 제외", "owner_user_id": "담당 계정", "test_level": "테스트 단계",
            "weight": "가중치", "kind": "종류", "baseline_start": "기준 시작", "baseline_end": "기준 종료", "steps_to_reproduce": "재현 절차"}
PRIORITY_KO = {"URGENT": "긴급", "HIGH": "높음", "MEDIUM": "보통", "LOW": "낮음"}


def _value(kind: str, field: str, v: str | None, names: dict[str, str]) -> str:
    if v is None or v == "":
        return "없음"
    if field == "status":
        table = {"TASK": {k: TASK_LABEL[T.display_status(k)] for k in T.DISPLAY}, "WBS": WBS_LABEL, "DEFECT": quality.DEFECT_LABEL,
                 "TEST_RUN": quality.RUN_STATUS_LABEL}.get(kind, {})
        return table.get(v, v)
    if field == "priority":
        return PRIORITY_KO.get(v, v)
    if field == "severity":
        return quality.SEVERITY_LABEL.get(v, v)
    if field in ("assignee_user_id", "owner_user_id"):
        return names.get(v, "다른 계정")
    if field == "progress":
        return f"{v}%"
    return v[:80]


def my_activity(db: Session, user: User, projects: list[Project], limit: int = 10) -> list[dict]:
    """The user's own recent changes (task history and SI record history) in these projects, in words."""
    pids = [p.id for p in projects]
    if not pids:
        return []
    code = {p.id: p.project_code for p in projects}
    raw = [("TASK", h.created_at, h.field, h.new_value, h.project_id)
           for h in db.scalars(select(ActionItemHistory).where(ActionItemHistory.changed_by == user.username, ActionItemHistory.project_id.in_(pids))
                               .order_by(ActionItemHistory.created_at.desc()).limit(limit))]
    raw += [(h.target_type, h.at, h.field, h.new_value, h.project_id)
            for h in db.scalars(select(EntityHistory).where(EntityHistory.changed_by == user.username, EntityHistory.project_id.in_(pids))
                                .order_by(EntityHistory.at.desc()).limit(limit))]
    raw.sort(key=lambda r: r[1], reverse=True)
    raw = raw[:limit]
    ids = {v for _, _, f, v, _ in raw if f == "assignee_user_id" and v}
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [{"at": _ts(at), "what": f"{'회의 업무' if kind == 'TASK' else HIST_TARGET.get(kind, kind)} · {FIELD_KO.get(f, f)}", "project_code": code.get(pid or "", ""),
             "new": _value(kind, f, v, names)} for kind, at, f, v, pid in raw]


HIST_TARGET = {"WBS": "WBS", "WBS_ITEM": "WBS", "REQUIREMENT": "요구사항", "CHANGE_REQUEST": "변경 요청", "DELIVERABLE": "산출물", "TEST_CASE": "테스트 케이스",
               "TEST_RUN": "테스트 차수", "DEFECT": "결함", "PROJECT": "프로젝트", "PROJECT_MEMBER": "구성원", "PHASE": "단계"}


def my_schedule(db: Session, user: User, projects: list[Project], today: date, days: int = 14) -> dict:
    """Decision D5: dates only — my items' due dates, milestones and project end dates in my projects, meetings on file."""
    end = today + timedelta(days=days - 1)
    pids = [p.id for p in projects]
    entries = [{"date": i["due"], "kind": i["kind"], "title": i["title"], "project_code": i["project_code"], "href": i["href"], "overdue": i["overdue"],
                "status_label": i["status_label"]}
               for i in my_items(db, user, projects, today) if i["due"] and i["due"] <= end.isoformat()]
    if pids:
        code = {p.id: p.project_code for p in projects}
        for w in db.scalars(select(WbsItem).where(WbsItem.project_id.in_(pids), WbsItem.deleted_at.is_(None), WbsItem.kind == "MILESTONE",
                                                   WbsItem.planned_end >= today, WbsItem.planned_end <= end)):
            entries.append({"date": w.planned_end.isoformat(), "kind": "MILESTONE", "title": w.title, "project_code": code[w.project_id],
                            "href": f"/projects/{w.project_id}?tab=wbs", "overdue": False, "status_label": WBS_LABEL.get(w.status, w.status)})
        for p in projects:
            if p.end_date and today <= p.end_date <= end:
                entries.append({"date": p.end_date.isoformat(), "kind": "PROJECT_END", "title": f"{p.name} 종료 예정", "project_code": p.project_code,
                                "href": f"/projects/{p.id}", "overdue": False, "status_label": None})
        for m in db.scalars(select(Meeting).where(Meeting.project_id.in_(pids), Meeting.meeting_date >= today, Meeting.meeting_date <= end)):
            entries.append({"date": m.meeting_date.isoformat(), "kind": "MEETING", "title": m.title, "project_code": code.get(m.project_id or "", ""),
                            "href": f"/meetings/{m.id}", "overdue": False, "status_label": None})
    overdue = [e for e in entries if e["overdue"]]
    upcoming = sorted((e for e in entries if not e["overdue"]), key=lambda e: (e["date"], e["kind"], e["title"]))
    return {"today": today.isoformat(), "end": end.isoformat(), "projects": [_p(p) for p in projects], "overdue": overdue, "entries": upcoming}


# ---- developer (also MEMBER) dashboard ------------------------------------------------------------------------------------


def developer(db: Session, user: User, projects: list[Project], today: date) -> dict:
    pids = [p.id for p in projects]
    code = {p.id: p.project_code for p in projects}
    week_end = _week_end(today)
    items = [i for i in my_items(db, user, projects, today) if i["column"] in ("TODO", "IN_PROGRESS") and i["kind"] != "TEST"]
    my_wbs = [i for i in items if i["kind"] == "WBS"]
    my_defects = [i for i in items if i["kind"] == "DEFECT"]

    reviews = list(db.scalars(select(Deliverable).where(Deliverable.project_id.in_(pids), Deliverable.deleted_at.is_(None), Deliverable.status == "REVIEW",
                                                        or_(Deliverable.reviewer_user_id == user.id, Deliverable.approver_user_id == user.id)))) if pids else []

    # requirements linked to my WBS / defects that changed in the last 14 days
    mine_ids = {i["id"] for i in my_wbs + my_defects}
    req_via: dict[str, list[str]] = defaultdict(list)
    title_of = {i["id"]: i["title"] for i in my_wbs} | {i["id"]: i["title"].split(" ", 1)[0] for i in my_defects}
    if mine_ids:
        for lk in db.scalars(select(TraceabilityLink).where(TraceabilityLink.project_id.in_(pids), TraceabilityLink.deleted_at.is_(None),
                                                            TraceabilityLink.approval_status == "CONFIRMED",
                                                            or_(TraceabilityLink.source_id.in_(mine_ids), TraceabilityLink.target_id.in_(mine_ids)))):
            if lk.source_type == "REQUIREMENT" and lk.target_id in mine_ids:
                req_via[lk.source_id].append(title_of[lk.target_id])
            elif lk.target_type == "REQUIREMENT" and lk.source_id in mine_ids:
                req_via[lk.target_id].append(title_of[lk.source_id])
    since = datetime.combine(today - timedelta(days=14), datetime.min.time(), tzinfo=UTC)
    req_changes = []
    if req_via:
        for r in db.scalars(select(Requirement).where(Requirement.id.in_(req_via), Requirement.deleted_at.is_(None)).order_by(Requirement.updated_at.desc())):
            if r.updated_at and (r.updated_at if r.updated_at.tzinfo else r.updated_at.replace(tzinfo=UTC)) >= since:
                req_changes.append({"id": r.id, "code": r.req_code, "title": r.title, "project_code": code[r.project_id], "version": r.current_version,
                                    "changed_at": _ts(r.updated_at), "via": sorted(set(req_via[r.id])), "href": f"/projects/{r.project_id}?tab=requirements"})

    decisions = [{"id": d.id, "text": d.decision_content, "date": d.decision_date.isoformat() if d.decision_date else None, "project_code": code[d.project_id],
                  "href": f"/meetings/{d.meeting_id}" if d.meeting_id else f"/projects/{d.project_id}?tab=decisions"}
                 for d in db.scalars(select(ProjectDecision).where(ProjectDecision.project_id.in_(pids), ProjectDecision.review_status == "CONFIRMED",
                                                                   ProjectDecision.created_at >= since).order_by(ProjectDecision.created_at.desc()).limit(5))] if pids else []

    overdue = [i for i in items if i["overdue"]]
    late_start = [w for w in my_wbs if w["status"] == "NOT_STARTED" and w["start"] and w["start"] < today.isoformat()]
    reopened = [d for d in my_defects if d["status"] == "REOPENED"]
    attention = []
    if overdue:
        attention.append({"text": f"마감이 지난 업무 {len(overdue)}건", "tone": "danger", "href": overdue[0]["href"]})
    if late_start:
        attention.append({"text": f"시작 예정일이 지났는데 시작 전인 WBS {len(late_start)}건", "tone": "warning", "href": late_start[0]["href"]})
    if reopened:
        attention.append({"text": f"다시 열린 결함 {len(reopened)}건", "tone": "warning", "href": reopened[0]["href"]})
    if req_changes:
        attention.append({"text": f"내 업무와 연결된 요구사항 변경 {len(req_changes)}건", "tone": "info", "href": req_changes[0]["href"]})

    return {
        "today": today.isoformat(),
        "projects": [_p(p) for p in projects],
        "metrics": {
            "today": sum(1 for i in items if i["due"] == today.isoformat()),
            "in_progress": sum(1 for i in items if i["status"] in ("IN_PROGRESS",)),
            "due_week": sum(1 for i in items if i["due"] and today.isoformat() <= i["due"] <= week_end.isoformat()),
            "overdue": len(overdue),
            "defects": len(my_defects),
            "reviews": len(reviews),
            "total": len(items),
        },
        "items": items[:50],
        "reviews": [{"id": d.id, "title": d.title, "project_code": code[d.project_id], "due": d.due_date.isoformat() if d.due_date else None,
                     "role": "검토" if d.reviewer_user_id == user.id else "승인", "href": f"/projects/{d.project_id}?tab=deliverables"} for d in reviews],
        "requirement_changes": req_changes,
        "decisions": decisions,
        "attention": attention,
        "activity": my_activity(db, user, projects),
    }


# ---- QA / tester ------------------------------------------------------------------------------------------------------


def qa(db: Session, user: User, projects: list[Project], today: date) -> dict:
    pids = [p.id for p in projects]
    code = {p.id: p.project_code for p in projects}
    runs = list(db.scalars(select(TestRun).where(TestRun.project_id.in_(pids), TestRun.deleted_at.is_(None), TestRun.status != "DONE")
                           .order_by(TestRun.planned_end.is_(None), TestRun.planned_end))) if pids else []
    counts = quality.run_counts(db, {r.id for r in runs})
    mine = [r for r in runs if r.owner_user_id == user.id]
    shown = mine or runs  # no run of my own yet → the project's active runs
    run_rows = []
    for r in shown:
        c = counts[r.id]
        run_rows.append({"id": r.id, "name": r.name, "project_code": code[r.project_id], "status": r.status, "status_label": quality.RUN_STATUS_LABEL[r.status],
                         "mine": r.owner_user_id == user.id, "counts": c, "planned_end": r.planned_end.isoformat() if r.planned_end else None,
                         "pass_rate": round(c["PASS"] / c["total"], 3) if c["total"] else None,
                         "executed_rate": round((c["total"] - c["NOT_RUN"]) / c["total"], 3) if c["total"] else None,
                         "href": f"/quality/runs/{r.id}"})  # PHASE 7: the execution screen
    agg = {k: sum(counts[r.id][k] for r in shown) for k in ("PASS", "FAIL", "BLOCKED", "NOT_RUN", "total")}

    retest = list(db.scalars(select(Defect).where(Defect.project_id.in_(pids), Defect.deleted_at.is_(None), Defect.status == "RESOLVED")
                             .order_by(Defect.resolved_at))) if pids else []
    counted = with_test = 0
    uncovered = []
    for p in projects:
        reqs = list(db.scalars(select(Requirement).where(Requirement.project_id == p.id, Requirement.deleted_at.is_(None), Requirement.status.in_(quality.REQ_COUNTED))
                               .order_by(Requirement.req_no)))
        tested = quality.requirement_tests(db, p.id, {r.id for r in reqs}) if reqs else {}
        counted += len(reqs)
        with_test += sum(1 for r in reqs if r.id in tested)
        uncovered += [{"id": r.id, "code": r.req_code, "title": r.title, "project_code": p.project_code, "href": f"/projects/{p.id}?tab=requirements"}
                      for r in reqs if r.id not in tested]
    return {
        "today": today.isoformat(),
        "projects": [_p(p) for p in projects],
        "runs_are_mine": bool(mine),
        "metrics": {
            "runs": len(shown),
            "not_run": agg["NOT_RUN"],
            "pass_rate": round(agg["PASS"] / agg["total"], 3) if agg["total"] else None,
            "failed": agg["FAIL"] + agg["BLOCKED"],
            "retest": len(retest),
            "coverage": round(with_test / counted, 3) if counted else None,
            "requirements_counted": counted,
        },
        "runs": run_rows,
        "retest": [{"id": d.id, "title": f"{d.df_code} {d.title}", "project_code": code[d.project_id], "severity": d.severity,
                    "severity_label": quality.SEVERITY_LABEL.get(d.severity, d.severity), "resolved_at": _ts(d.resolved_at), "href": "/quality?tab=retest"}
                   for d in retest[:20]],
        "uncovered": uncovered[:20],
        "uncovered_total": len(uncovered),
    }


# ---- PL ------------------------------------------------------------------------------------------------------------------


def pl(db: Session, user: User, projects: list[Project], today: date) -> dict:
    pids = [p.id for p in projects]
    code = {p.id: p.project_code for p in projects}
    week_end = _week_end(today)
    tasks = list(db.scalars(select(WbsItem).where(WbsItem.project_id.in_(pids), WbsItem.deleted_at.is_(None), WbsItem.kind == "TASK"))) if pids else []
    open_tasks = [w for w in tasks if w.status not in wbs.CLOSED]
    live = [w for w in tasks if w.status != "CANCELLED"]
    overdue = [w for w in open_tasks if w.planned_end and w.planned_end < today]
    due_week = [w for w in open_tasks if w.planned_end and today <= w.planned_end <= week_end]
    unassigned = [w for w in open_tasks if not w.assignee_user_id and not w.assignee_name]
    defects = list(db.scalars(_open_defects(db, pids))) if pids else []
    reviews = list(db.scalars(select(Deliverable).where(Deliverable.project_id.in_(pids), Deliverable.deleted_at.is_(None), Deliverable.status == "REVIEW"))) if pids else []

    members = db.execute(select(ProjectMember.user_id, ProjectMember.project_role, ProjectMember.project_id, User.display_name, User.username)
                         .join(User, User.id == ProjectMember.user_id)
                         .where(ProjectMember.project_id.in_(pids), ProjectMember.left_at.is_(None))).all() if pids else []
    team: dict[str, dict] = {}
    for uid, role, pid, dn, un in members:
        t = team.setdefault(uid, {"user_id": uid, "name": dn or un, "roles": set(), "projects": set(), "in_progress": 0, "open": 0, "due_week": 0, "overdue": 0, "defects": 0})
        t["roles"].add(access.ROLE_LABEL.get(role, role))
        t["projects"].add(code[pid])
    for w in open_tasks:
        t = team.get(w.assignee_user_id or "")
        if t is None:
            continue
        t["open"] += 1
        t["in_progress"] += w.status == "IN_PROGRESS"
        t["due_week"] += w in due_week
        t["overdue"] += w in overdue
    for d in defects:
        if d.assignee_user_id in team:
            team[d.assignee_user_id]["defects"] += 1
    team_rows = sorted(({**t, "roles": sorted(t["roles"]), "projects": sorted(t["projects"])} for t in team.values()),
                       key=lambda t: (-t["overdue"], -t["open"], t["name"]))

    schedule = sorted((w for w in open_tasks if w.planned_end and w.planned_end <= today + timedelta(days=14)), key=lambda w: w.planned_end)[:10]
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_({w.assignee_user_id for w in schedule if w.assignee_user_id})))}
    runs = list(db.scalars(select(TestRun).where(TestRun.project_id.in_(pids), TestRun.deleted_at.is_(None), TestRun.status == "IN_PROGRESS"))) if pids else []
    rc = quality.run_counts(db, {r.id for r in runs})
    weights = [(w.weight or 1.0) for w in live]
    progress = round(sum((w.weight or 1.0) * (100 if w.status == "DONE" else w.progress) for w in live) / sum(weights) / 100, 3) if live else None
    serious = sorted((d for d in defects if d.severity in ("CRITICAL", "MAJOR")), key=lambda d: (SEVERITY_ORDER[d.severity], d.created_at))

    return {
        "today": today.isoformat(),
        "projects": [_p(p) for p in projects],
        "metrics": {
            "progress": progress,
            "overdue": len(overdue),
            "unassigned": len(unassigned),
            "reviews": len(reviews),
            "defects": len(defects),
            "critical": sum(1 for d in defects if d.severity == "CRITICAL"),
            "due_week": len(due_week),
            "wbs_total": len(live),
        },
        "team": team_rows,
        "schedule": [{"id": w.id, "title": w.title, "project_code": code[w.project_id], "planned_end": w.planned_end.isoformat(), "progress": w.progress,
                      "status_label": WBS_LABEL.get(w.status, w.status), "assignee": names.get(w.assignee_user_id or "") or w.assignee_name,
                      "overdue": w.planned_end < today, "href": f"/projects/{w.project_id}?tab=wbs"} for w in schedule],
        "issues": [{"id": d.id, "title": f"{d.df_code} {d.title}", "project_code": code[d.project_id], "severity": d.severity,
                    "severity_label": quality.SEVERITY_LABEL.get(d.severity, d.severity), "status_label": quality.DEFECT_LABEL.get(d.status, d.status),
                    "assignee": d.assignee_name, "href": f"/projects/{d.project_id}?tab=quality"} for d in serious[:8]],
        "reviews": [{"id": d.id, "title": d.title, "project_code": code[d.project_id], "reviewer": d.reviewer_name, "approver": d.approver_name,
                     "href": f"/projects/{d.project_id}?tab=deliverables"} for d in reviews[:8]],
        "tests": [{"id": r.id, "name": r.name, "project_code": code[r.project_id], "counts": rc[r.id],
                   "pass_rate": round(rc[r.id]["PASS"] / rc[r.id]["total"], 3) if rc[r.id]["total"] else None, "href": f"/projects/{r.project_id}?tab=quality"}
                  for r in runs],
    }
