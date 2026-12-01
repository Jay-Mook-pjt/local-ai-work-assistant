"""Role-based workspace PHASE 5: one work item on one screen (docs/role-workspace/PHASE0-analysis.md §8.3, §9).

A work item is a WBS task, a meeting task, a defect or a test run. Its screen shows the item, its traceability links
(stored + derived, services/si/trace.py), the tests and defects around it, and one timeline of its change history and
the people's work logs (work_logs). The AI panel asks the local LLM with this item as fixed context.

Boundaries:
* The item must be in a project the user can see (project.view), else it does not exist for them (404).
* Links only ever join objects of the SAME project (trace.validate); a neighbour that has moved away is hidden.
* AI context: only with `ai.context` on the item's project, only CONFIRMED links (never an unconfirmed proposal), re-read
  when the answer is made. AI output is a suggestion; nothing here changes a record.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import access
from app.models import (ActionItem, ActionItemHistory, Defect, EntityHistory, KnowledgeChunk, KnowledgeDocument, Meeting, MeetingMinutes, Project,
                        ProjectDecision, ProjectIssue, Requirement, TestCase, TestResult, TestRun, TraceabilityLink, User, WbsItem, WorkLog, utcnow)
from app.services import task as T
from app.services import workspace_view as wv
from app.services.si import quality, trace
from app.services.si import requirement as req_service
from app.services.task import accounts

KINDS = ("WBS", "TASK", "DEFECT", "TEST")
KIND_LABEL = {"WBS": "WBS", "TASK": "회의 업무", "DEFECT": "결함", "TEST": "테스트 차수"}
TRACE_TYPE = {"WBS": "WBS", "TASK": "TASK", "DEFECT": "DEFECT"}  # a test run is not a traceability object
HIST_TYPE = {"WBS": "WBS", "DEFECT": "DEFECT", "TEST": "TEST_RUN"}  # entity_history target types (meeting tasks: action_item_history)
LOG_KINDS = {"COMMENT": "댓글", "WORK": "수행 기록", "CODE_REF": "코드 참조"}
BODY_MAX, PATH_MAX = 4000, 300
TIMELINE_MAX = 150


class DetailError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class Target:
    kind: str
    obj: WbsItem | ActionItem | Defect | TestRun
    project: Project
    title: str


def load(db: Session, user: User | None, kind: str, oid: str) -> Target:
    """The item, if it exists and its project is visible to the user. Otherwise 404 (no difference between the two)."""
    obj: WbsItem | ActionItem | Defect | TestRun | None = None
    title = ""
    if kind == "WBS":
        obj = db.get(WbsItem, oid)
        obj = obj if obj is not None and obj.deleted_at is None else None
        title = obj.title if obj else ""
    elif kind == "TASK":
        obj = db.get(ActionItem, oid)
        title = obj.task if obj else ""
    elif kind == "DEFECT":
        obj = db.get(Defect, oid)
        obj = obj if obj is not None and obj.deleted_at is None else None
        title = f"{obj.df_code} {obj.title}" if obj else ""
    elif kind == "TEST":
        obj = db.get(TestRun, oid)
        obj = obj if obj is not None and obj.deleted_at is None else None
        title = obj.name if obj else ""
    pid = getattr(obj, "project_id", None) if obj is not None else None
    project = db.get(Project, pid) if pid else None
    if obj is None or project is None or not access.can(db, user, "project.view", project.id):
        raise DetailError("업무를 찾을 수 없습니다.", 404)  # also a meeting task without a project: it has no project to check against
    return Target(kind, obj, project, title)


def _d(v: date | None) -> str | None:
    return v.isoformat() if v else None


def _names(db: Session, ids: set[str]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def _by_username(db: Session, usernames: set[str]) -> dict[str, str]:
    usernames = {u for u in usernames if u}
    return {u.username: u.display_name or u.username for u in db.scalars(select(User).where(User.username.in_(usernames)))} if usernames else {}


# ---- the item itself --------------------------------------------------------------------------------------------------------


def _head(db: Session, user: User, t: Target, today: date) -> dict:
    o, pid = t.obj, t.project.id
    facts: list[dict] = []  # extra label → value lines for the overview
    out: dict = {"assignee_user_id": None, "by_name": False, "priority": None, "severity": None, "severity_label": None, "progress": None,
                 "start": None, "due": None, "description": None}
    if t.kind == "WBS":
        w: WbsItem = o  # type: ignore[assignment]
        mine = w.assignee_user_id == user.id
        may = access.can(db, user, "wbs.edit", pid) or (mine and access.can(db, user, "wbs.progress", pid))
        out |= {"status": w.status, "status_label": wv.WBS_LABEL.get(w.status, w.status), "assignee": w.assignee_name, "assignee_user_id": w.assignee_user_id,
                "start": _d(w.planned_start), "due": _d(w.planned_end), "progress": w.progress, "description": w.description,
                "moves": wv.wbs_moves(w) if may and w.kind == "TASK" else []}
        facts += [{"label": "실적", "value": f"{_d(w.actual_start) or '–'} ~ {_d(w.actual_end) or '–'}"}]
        if w.baseline_start or w.baseline_end:
            facts.append({"label": "기준 일정", "value": f"{_d(w.baseline_start) or '–'} ~ {_d(w.baseline_end) or '–'}"})
        if w.kind == "MILESTONE":
            facts.append({"label": "종류", "value": "마일스톤"})
    elif t.kind == "TASK":
        a: ActionItem = o  # type: ignore[assignment]
        uid, how = accounts.resolve(db, [a])[a.id]
        shown = T.display_status(a.status)
        may = accounts.is_assignee(a, user) or access.can(db, user, "task.edit", pid)
        m = db.get(Meeting, a.meeting_id)
        out |= {"status": shown, "status_label": wv.TASK_LABEL.get(shown, shown), "assignee": a.assignee, "assignee_user_id": uid, "by_name": how == accounts.NAME,
                "start": _d(a.start_date), "due": _d(a.due_date), "priority": a.priority, "description": a.task_description,
                "moves": wv.task_moves(shown) if may else []}
        if m is not None:
            facts.append({"label": "나온 회의", "value": f"{m.title} ({_d(m.meeting_date) or '날짜 없음'})", "href": f"/meetings/{m.id}"})
        if a.deadline and a.deadline != "미확인":
            facts.append({"label": "회의에서 말한 기한", "value": a.deadline})
        if a.blocked_reason:
            facts.append({"label": "보류 사유", "value": a.blocked_reason})
        if a.evidence:
            facts.append({"label": "근거 발언", "value": a.evidence[:300]})
    elif t.kind == "DEFECT":
        d: Defect = o  # type: ignore[assignment]
        manage = access.can(db, user, "defect.manage", pid)
        out |= {"status": d.status, "status_label": quality.DEFECT_LABEL.get(d.status, d.status), "assignee": d.assignee_name, "assignee_user_id": d.assignee_user_id,
                "priority": d.priority, "severity": d.severity, "severity_label": quality.SEVERITY_LABEL.get(d.severity, d.severity), "description": d.description,
                "moves": wv.defect_moves(d, user, manage=manage)}
        if d.steps_to_reproduce:
            facts.append({"label": "재현 절차", "value": d.steps_to_reproduce})
        if d.resolution:
            facts.append({"label": "조치 내용", "value": d.resolution})
        if d.reopen_count:
            facts.append({"label": "다시 열린 횟수", "value": f"{d.reopen_count}회"})
    else:
        r: TestRun = o  # type: ignore[assignment]
        out |= {"status": r.status, "status_label": quality.RUN_STATUS_LABEL[r.status], "assignee": r.owner_name, "assignee_user_id": r.owner_user_id,
                "start": _d(r.planned_start), "due": _d(r.planned_end), "moves": []}
        facts.append({"label": "테스트 단계", "value": quality.LEVEL_LABEL.get(r.test_level, r.test_level)})
    if out["assignee_user_id"] and not out.get("assignee"):
        out["assignee"] = _names(db, {out["assignee_user_id"]}).get(out["assignee_user_id"])
    column = wv.COLUMN_OF[t.kind].get(out["status"], "TODO")
    out |= {"facts": facts, "column": column, "overdue": bool(out["due"] and out["due"] < today.isoformat() and column != "DONE"),
            "mine": out["assignee_user_id"] == user.id}
    return out


# ---- links, tests, defects ---------------------------------------------------------------------------------------------------


def _href(db: Session, pid: str, type_: str, oid: str) -> str | None:
    if type_ in ("WBS", "TASK", "DEFECT"):
        return wv.detail_href(type_, oid)
    if type_ == "MEETING":
        return f"/meetings/{oid}"
    if type_ in ("DECISION", "ISSUE"):
        x = db.get(ProjectDecision if type_ == "DECISION" else ProjectIssue, oid)
        return f"/meetings/{x.meeting_id}" if x is not None and x.meeting_id else f"/projects/{pid}?tab={'decisions' if type_ == 'DECISION' else 'issues'}"
    if type_ == "DOCUMENT":
        return f"/documents?doc={oid}"
    tab = {"REQUIREMENT": "requirements", "CHANGE_REQUEST": "changes", "DELIVERABLE": "deliverables", "TEST_CASE": "quality", "TEST_RESULT": "quality"}.get(type_)
    return f"/projects/{pid}?tab={tab}" if tab else None


def _links(db: Session, t: Target) -> list[dict]:
    if t.kind not in TRACE_TYPE:
        return []
    try:
        res = trace.links_of(db, t.project.id, TRACE_TYPE[t.kind], t.obj.id)
    except Exception:  # noqa: BLE001 - e.g. a meeting task whose meeting moved: no links rather than no screen
        return []
    for it in res["links"]:
        it["other"]["href"] = _href(db, t.project.id, it["other"]["type"], it["other"]["id"])
    return res["links"]


def _latest_results(db: Session, case_ids: list[str]) -> dict[str, TestResult]:
    out: dict[str, TestResult] = {}
    if not case_ids:
        return out
    for r in db.scalars(select(TestResult).where(TestResult.test_case_id.in_(case_ids), TestResult.executed_at.is_not(None)).order_by(TestResult.executed_at)):
        out[r.test_case_id] = r  # the last one wins
    return out


def _tests(db: Session, t: Target, links: list[dict]) -> dict:
    """Test cases and defects around the item: directly linked, or (for its requirements) the cases validating them.
    A test run lists its own cases and the defects found while running it."""
    pid = t.project.id
    cases: dict[str, set[str]] = {}  # case id → via (requirement codes, or "직접 연결")
    defect_ids: dict[str, set[str]] = {}
    if t.kind == "TEST":
        for cid in db.scalars(select(TestResult.test_case_id).where(TestResult.test_run_id == t.obj.id).distinct()):
            cases.setdefault(cid, set())
        result_ids = list(db.scalars(select(TestResult.id).where(TestResult.test_run_id == t.obj.id)))
        if result_ids:
            for did in db.scalars(select(Defect.id).where(Defect.found_in_result_id.in_(result_ids), Defect.deleted_at.is_(None))):
                defect_ids.setdefault(did, set()).add("이 차수에서 발견")
    confirmed = [x for x in links if x["approval_status"] == "CONFIRMED"]
    for x in confirmed:
        o = x["other"]
        if o["type"] == "TEST_CASE":
            cases.setdefault(o["id"], set()).add("직접 연결")
        elif o["type"] == "DEFECT":
            defect_ids.setdefault(o["id"], set()).add("직접 연결")
    reqs = {x["other"]["id"]: x["other"]["label"].split(" ", 1)[0] for x in confirmed if x["other"]["type"] == "REQUIREMENT"}
    if reqs:
        for lk in db.scalars(select(TraceabilityLink).where(TraceabilityLink.project_id == pid, TraceabilityLink.deleted_at.is_(None),
                                                            TraceabilityLink.approval_status == "CONFIRMED", TraceabilityLink.relation_type == "VALIDATES",
                                                            TraceabilityLink.source_type == "TEST_CASE", TraceabilityLink.target_type == "REQUIREMENT",
                                                            TraceabilityLink.target_id.in_(list(reqs)))):
            cases.setdefault(lk.source_id, set()).add(reqs[lk.target_id])
    rows = [c for c in db.scalars(select(TestCase).where(TestCase.id.in_(list(cases)), TestCase.project_id == pid, TestCase.deleted_at.is_(None)))] if cases else []
    if t.kind == "TEST":
        run_results = {r.test_case_id: r for r in db.scalars(select(TestResult).where(TestResult.test_run_id == t.obj.id).order_by(TestResult.attempt))}
        latest = run_results
    else:
        latest = _latest_results(db, [c.id for c in rows])
    for r in latest.values():  # defects found while running these cases
        if r.executed_at is not None:
            for did in db.scalars(select(Defect.id).where(Defect.found_in_result_id == r.id, Defect.deleted_at.is_(None))):
                defect_ids.setdefault(did, set()).add("테스트에서 발견")
    case_out = []
    for c in sorted(rows, key=lambda c: c.tc_no):
        r = latest.get(c.id)
        res = r.result if r is not None and (r.executed_at is not None or t.kind == "TEST") else None
        case_out.append({"id": c.id, "code": c.tc_code, "title": c.title, "result": res, "result_label": quality.RESULT_LABEL[res] if res else "실행 전",
                         "via": sorted(cases[c.id]), "href": f"/projects/{pid}?tab=quality"})
    defects = [d for d in db.scalars(select(Defect).where(Defect.id.in_(list(defect_ids)), Defect.project_id == pid, Defect.deleted_at.is_(None)))] if defect_ids else []
    defect_out = [{"id": d.id, "code": d.df_code, "title": d.title, "status": d.status, "status_label": quality.DEFECT_LABEL.get(d.status, d.status),
                   "severity": d.severity, "severity_label": quality.SEVERITY_LABEL.get(d.severity, d.severity), "open": d.status in quality.DEFECT_OPEN,
                   "via": sorted(defect_ids[d.id]), "href": wv.detail_href("DEFECT", d.id)}
                  for d in sorted(defects, key=lambda d: (d.status not in quality.DEFECT_OPEN, d.df_no)) if not (t.kind == "DEFECT" and d.id == t.obj.id)]
    counts = {k: sum(1 for c in case_out if c["result"] == k) for k in ("PASS", "FAIL", "BLOCKED")}
    counts["NOT_RUN"] = len(case_out) - sum(counts.values())
    return {"cases": case_out, "defects": defect_out, "counts": counts}


# ---- timeline: change history + work logs -------------------------------------------------------------------------------------


def _log_out(lg: WorkLog, user: User) -> dict:
    return {"type": "LOG", "id": lg.id, "at": lg.created_at.isoformat(), "kind": lg.kind, "kind_label": LOG_KINDS[lg.kind], "by": lg.author, "body": lg.body,
            "ref_path": lg.ref_path, "mine": lg.user_id == user.id}


def logs_of(db: Session, kind: str, oid: str, limit: int = TIMELINE_MAX) -> list[WorkLog]:
    return list(db.scalars(select(WorkLog).where(WorkLog.object_type == kind, WorkLog.object_id == oid, WorkLog.deleted_at.is_(None))
                           .order_by(WorkLog.created_at.desc()).limit(limit)))


def _timeline(db: Session, user: User, t: Target) -> list[dict]:
    hist_kind = "TASK" if t.kind == "TASK" else HIST_TYPE[t.kind]
    if t.kind == "TASK":
        rows = [(h.created_at, h.field, h.old_value, h.new_value, h.changed_by, h.evidence)
                for h in db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id == t.obj.id).order_by(ActionItemHistory.created_at.desc())
                                    .limit(TIMELINE_MAX))]
    else:
        rows = [(h.at, h.field, h.old_value, h.new_value, h.changed_by, h.evidence)
                for h in db.scalars(select(EntityHistory).where(EntityHistory.target_type == HIST_TYPE[t.kind], EntityHistory.target_id == t.obj.id)
                                    .order_by(EntityHistory.at.desc()).limit(TIMELINE_MAX))]
    ids = {v for _, f, o, n, _, _ in rows if f in ("assignee_user_id", "owner_user_id") for v in (o, n) if v}
    names = _names(db, ids)
    people = _by_username(db, {r[4] for r in rows})
    out = [{"type": "CHANGE", "at": at.isoformat(), "what": wv.FIELD_KO.get(f, f), "old": wv._value(hist_kind, f, o, names), "new": wv._value(hist_kind, f, n, names),
            "by": people.get(by, by), "note": ev} for at, f, o, n, by, ev in rows]
    out += [_log_out(lg, user) for lg in logs_of(db, t.kind, t.obj.id)]
    out.sort(key=lambda e: e["at"], reverse=True)
    return out[:TIMELINE_MAX]


def detail(db: Session, user: User, kind: str, oid: str, today: date) -> dict:
    t = load(db, user, kind, oid)
    pid = t.project.id
    links = _links(db, t)
    return {
        "kind": t.kind, "kind_label": KIND_LABEL[t.kind], "id": t.obj.id, "title": t.title,
        "project": {"id": pid, "code": t.project.project_code, "name": t.project.name},
        **_head(db, user, t, today),
        "source_href": wv.source_href(t.kind, pid),
        "trace_type": TRACE_TYPE.get(t.kind),
        "links": links,
        "tests": _tests(db, t, links),
        "timeline": _timeline(db, user, t),
        "can": {"log": access.can(db, user, "worklog.write", pid), "link": t.kind in TRACE_TYPE and access.can(db, user, "link.create", pid),
                "ai": access.can(db, user, "ai.context", pid)},
    }


# ---- work logs ------------------------------------------------------------------------------------------------------------------


def _clean_path(p: str | None) -> str | None:
    p = (p or "").strip()
    if not p:
        return None
    if len(p) > PATH_MAX:
        raise DetailError(f"코드 경로는 {PATH_MAX}자 이내로 적으세요.", 422)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in p):
        raise DetailError("코드 경로는 한 줄로 적으세요.", 422)
    if "://" in p:
        raise DetailError("코드 경로에는 주소(URL)가 아닌 파일 경로를 적으세요. 예: src/pay/api.py:42", 422)
    return p


def add_log(db: Session, user: User, t: Target, *, kind: str, body: str, ref_path: str | None) -> WorkLog:
    """A person's own comment / work record / code reference. The path is only text; nothing opens or reads it."""
    if kind not in LOG_KINDS:
        raise DetailError("알 수 없는 기록 종류입니다.", 422)
    body = (body or "").strip()
    if len(body) > BODY_MAX:
        raise DetailError(f"내용은 {BODY_MAX}자 이내로 적으세요.", 422)
    path = _clean_path(ref_path) if kind == "CODE_REF" else None
    if kind == "CODE_REF" and not path:
        raise DetailError("코드 경로를 적으세요. 예: src/pay/api.py:42", 422)
    if kind != "CODE_REF" and not body:
        raise DetailError("내용을 적으세요.", 422)
    lg = WorkLog(project_id=t.project.id, object_type=t.kind, object_id=t.obj.id, user_id=user.id, author=user.display_name or user.username, kind=kind,
                 body=body, ref_path=path)
    db.add(lg)
    db.commit()
    return lg


def remove_log(db: Session, user: User, log_id: str) -> WorkLog:
    """Only the author removes their own record; the row stays (marked deleted)."""
    lg = db.get(WorkLog, log_id)
    if lg is None or lg.deleted_at is not None or not access.can(db, user, "project.view", lg.project_id):
        raise DetailError("기록을 찾을 수 없습니다.", 404)
    if lg.user_id != user.id:
        raise DetailError("본인이 쓴 기록만 지울 수 있습니다.", 403)
    lg.deleted_at = utcnow()
    db.commit()
    return lg


# ---- AI context (the item + its confirmed neighbours + recent work logs) --------------------------------------------------------


@dataclass
class Context:
    project: Project
    title: str
    kind_label: str
    role_label: str | None
    sources: list  # chat.retrieval.Source, first = the item itself


def _clip(s: str | None, n: int = 420) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _neighbour_text(db: Session, type_: str, oid: str) -> tuple[str, dict]:
    """A short text of a linked record for the AI, and where it opens (chat source link)."""
    if type_ == "REQUIREMENT":
        r = db.get(Requirement, oid)
        parts = [f"v{r.current_version}", req_service.STATUS_LABEL.get(r.status, r.status), f"최근 수정 {r.updated_at.astimezone().date().isoformat()}",
                 (r.description or "").strip(), f"인수 조건: {r.acceptance_criteria or '없음'}"]
        return _clip(" · ".join(p for p in parts if p)), {"type": "project", "project_id": r.project_id, "tab": "requirements"}
    if type_ == "MEETING":
        m = db.get(Meeting, oid)
        mn = db.scalar(select(MeetingMinutes).where(MeetingMinutes.meeting_id == oid))
        return _clip(mn.meeting_summary if mn and mn.meeting_summary else "(회의록 없음)"), {"type": "meeting", "meeting_id": m.id}
    if type_ == "DECISION":
        d = db.get(ProjectDecision, oid)
        return _clip(f"{d.decision_content} (상태 {d.status})"), ({"type": "meeting", "meeting_id": d.meeting_id} if d.meeting_id else
                                                                   {"type": "project", "project_id": d.project_id, "tab": "decisions"})
    if type_ == "ISSUE":
        i = db.get(ProjectIssue, oid)
        return _clip(f"{i.issue_title} · {i.issue_description} (상태 {i.status})"), ({"type": "meeting", "meeting_id": i.meeting_id} if i.meeting_id else
                                                                                   {"type": "project", "project_id": i.project_id, "tab": "issues"})
    if type_ == "DOCUMENT":
        chunks = list(db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == oid).order_by(KnowledgeChunk.position).limit(2)))
        doc = db.get(KnowledgeDocument, oid)
        link = {"type": "document", "document_id": oid, "chunk_id": chunks[0].id} if chunks else {"type": "project", "project_id": doc.project_id, "tab": "documents"}
        return _clip(" ".join(c.text for c in chunks) or "(본문 텍스트 없음)"), link
    if type_ == "TEST_CASE":
        c = db.get(TestCase, oid)
        return _clip(f"절차: {' / '.join(c.steps or [])} · 기대 결과: {c.expected}"), {"type": "project", "project_id": c.project_id, "tab": "quality"}
    if type_ == "DEFECT":
        d = db.get(Defect, oid)
        return (_clip(f"{quality.DEFECT_LABEL.get(d.status, d.status)} · {quality.SEVERITY_LABEL.get(d.severity, d.severity)} · {d.description}"),
                {"type": "work", "kind": "DEFECT", "id": d.id})
    if type_ == "WBS":
        w = db.get(WbsItem, oid)
        parts = [wv.WBS_LABEL.get(w.status, w.status), f"진척 {w.progress}%", f"{_d(w.planned_start) or '–'} ~ {_d(w.planned_end) or '–'}", (w.description or "").strip()]
        return _clip(" · ".join(p for p in parts if p)), {"type": "work", "kind": "WBS", "id": w.id}
    if type_ == "TASK":
        a = db.get(ActionItem, oid)
        return _clip(f"{wv.TASK_LABEL.get(T.display_status(a.status), a.status)} · 담당 {a.assignee} · 마감 {_d(a.due_date) or '없음'}"), {"type": "work", "kind": "TASK", "id": a.id}
    o = trace.resolve(db, type_, oid)
    return _clip(o.label if o else ""), {"type": "project", "project_id": o.project_id if o else "", "tab": "trace"}


def _item_text(head: dict) -> str:
    parts = [f"상태 {head['status_label']}", f"담당 {head.get('assignee') or '없음'}"]
    if head.get("start") or head.get("due"):
        parts.append(f"일정 {head.get('start') or '–'} ~ {head.get('due') or '–'}")
    if head.get("progress") is not None:
        parts.append(f"진척 {head['progress']}%")
    if head.get("severity_label"):
        parts.append(f"심각도 {head['severity_label']}")
    if head.get("description"):
        parts.append(f"설명: {head['description']}")
    parts += [f"{f['label']}: {f['value']}" for f in head["facts"]]
    return _clip(" · ".join(parts), 900)


MAX_NEIGHBOURS = 12


def context(db: Session, user: User, kind: str, oid: str, allowed: set[str] | None) -> Context | None:
    """None when the item is gone, no longer visible, or its project may not be given to AI for this user."""
    from app.services.chat.retrieval import Source  # noqa: PLC0415 (chat imports this module lazily as well)

    try:
        t = load(db, user, kind, oid)
    except DetailError:
        return None
    pr = t.project
    if (allowed is not None and pr.id not in allowed) or not access.can(db, user, "ai.context", pr.id):
        return None
    head = _head(db, user, t, date.today())
    src = [Source("WORK", pr.id, pr.name, f"{KIND_LABEL[kind]}: {t.title}", _item_text(head), head.get("due"), {"type": "work", "kind": kind, "id": t.obj.id})]
    from app.models import ProjectTechEnv  # noqa: PLC0415
    from app.services import tech_env  # noqa: PLC0415

    env = db.get(ProjectTechEnv, pr.id)
    if not tech_env.is_empty(env):  # PHASE 6: the technical environment is always part of the context
        src.append(Source("TECH_ENV", pr.id, pr.name, "프로젝트 기술 환경", tech_env.as_text(env), None, {"type": "project", "project_id": pr.id, "tab": "overview"}))
    links = [x for x in _links(db, t) if x["approval_status"] == "CONFIRMED"]
    for x in links[:MAX_NEIGHBOURS]:
        o = x["other"]
        try:
            text, link = _neighbour_text(db, o["type"], o["id"])
        except AttributeError:  # gone between the two reads
            continue
        src.append(Source(o["type"], pr.id, pr.name, f"{o['type_label']}({x['relation_label']}): {o['label']}", text, o.get("date"), link))
    tests = _tests(db, t, links)
    if tests["cases"] or tests["defects"]:
        lines = [f"{c['code']} {c['title']} — {c['result_label']}" for c in tests["cases"][:10]]
        lines += [f"{d['code']} {d['title']} — {d['status_label']}" for d in tests["defects"][:10]]
        src.append(Source("TESTS", pr.id, pr.name, "관련 테스트·결함", _clip(" / ".join(lines), 900), None, {"type": "project", "project_id": pr.id, "tab": "quality"}))
    logs = logs_of(db, kind, t.obj.id, limit=5)
    if logs:
        text = " / ".join(f"{lg.created_at.date().isoformat()} {lg.author} {LOG_KINDS[lg.kind]}: {lg.body}" + (f" ({lg.ref_path})" if lg.ref_path else "") for lg in logs)
        src.append(Source("WORK_LOG", pr.id, pr.name, "업무 기록(최근)", _clip(text, 900), None, {"type": "work", "kind": kind, "id": t.obj.id}))
    role = access.project_role(db, user, pr.id)
    role_label = access.ROLE_LABEL.get(role) if role else ("관리자" if access.is_admin(user) else None)
    return Context(pr, t.title, KIND_LABEL[kind], role_label, src)
