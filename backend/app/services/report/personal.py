"""Role-based workspace PHASE 8: the records of one person's work report (daily / weekly).

Achievements ("실적") come ONLY from what the person actually did in the period, as recorded by the app:
their WBS changes, defect moves, executed test results, meeting-task status changes and work logs. Items in progress,
next items and issues come from their assigned work now (workspace_view.my_items). Nothing is inferred; a period with
no record says so.

Also: the personal reports a PM / PL may quote in a project report (submitted, one project, period overlapping).
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import access
from app.models import (ActionItem, ActionItemHistory, Defect, EntityHistory, Project, Report, ReportVersion, TestResult, TestRun, User, WbsItem,
                        WorkLog)
from app.services import workspace_view as wv
from app.services.chat.retrieval import Source, _clip
from app.services.si import quality

TAG = {"ACHIEVEMENT": "[실적]", "ONGOING": "[진행 중]", "PLAN": "[예정]", "ISSUE": "[이슈]"}
RULES = ("작성 규칙: '실적' 섹션은 [실적] 기록만 근거로 씁니다. [진행 중]·[예정] 기록을 완료한 일처럼 쓰지 않습니다. "
         "기록이 없는 일은 쓰지 않습니다.")


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, time.min).astimezone(), datetime.combine(end, time.max).astimezone()


def _local(v: datetime) -> date:
    return v.astimezone().date()


def gather(db: Session, r: Report, projects: list[Project], today: date):
    """→ (sources, tables, facts). `projects` are the report's projects the owner can still see."""
    from app.services.report.data import Table  # noqa: PLC0415

    owner = db.get(User, r.owner_user_id) if r.owner_user_id else None
    if owner is None:
        return [], [], ["보고서 작성자 계정이 없습니다."]
    projects = [p for p in projects if access.can(db, owner, "project.view", p.id)]
    pids = [p.id for p in projects]
    name = {p.id: p.name for p in projects}
    start, end = r.period_start or today, r.period_end or today
    lo, hi = _bounds(start, end)
    src: list[Source] = []
    done_rows: list[tuple[str, str, str, str]] = []  # date, kind, text, project

    def add(kind: str, pid: str, title: str, text: str, when: date | None, link: dict) -> None:
        src.append(Source(kind, pid, name.get(pid, ""), f"{TAG[kind]} {title}", _clip(text, 420), when.isoformat() if when else None, link))

    if pids:
        # WBS changes made by the owner, one record per item
        wbs_changes: dict[str, list[EntityHistory]] = defaultdict(list)
        for h in db.scalars(select(EntityHistory).where(EntityHistory.target_type == "WBS", EntityHistory.changed_by == owner.username,
                                                        EntityHistory.project_id.in_(pids), EntityHistory.at >= lo, EntityHistory.at <= hi,
                                                        EntityHistory.field.in_(("status", "progress", "actual_start", "actual_end"))).order_by(EntityHistory.at)):
            wbs_changes[h.target_id].append(h)
        for wid, hs in wbs_changes.items():
            w = db.get(WbsItem, wid)
            if w is None or w.deleted_at is not None:
                continue
            bits = [f"{wv.FIELD_KO.get(h.field, h.field)} {wv._value('WBS', h.field, h.old_value, {})} → {wv._value('WBS', h.field, h.new_value, {})}" for h in hs]
            when = _local(hs[-1].at)
            add("ACHIEVEMENT", w.project_id, f"WBS: {w.title}", " · ".join(bits), when, {"type": "work", "kind": "WBS", "id": w.id})
            done_rows.append((when.isoformat(), "WBS", f"{w.title} — {bits[-1]}", name[w.project_id]))
        # defect moves made by the owner
        for h in db.scalars(select(EntityHistory).where(EntityHistory.target_type == "DEFECT", EntityHistory.changed_by == owner.username,
                                                        EntityHistory.project_id.in_(pids), EntityHistory.field == "status", EntityHistory.at >= lo,
                                                        EntityHistory.at <= hi).order_by(EntityHistory.at)):
            d = db.get(Defect, h.target_id)
            if d is None or d.deleted_at is not None:
                continue
            new = quality.DEFECT_LABEL.get(h.new_value or "", h.new_value)
            text = f"상태 {quality.DEFECT_LABEL.get(h.old_value or '', h.old_value)} → {new}" + (f" · 내용: {h.evidence}" if h.evidence else "")
            add("ACHIEVEMENT", d.project_id, f"결함 {d.df_code} {d.title}", text, _local(h.at), {"type": "work", "kind": "DEFECT", "id": d.id})
            done_rows.append((_local(h.at).isoformat(), "결함", f"{d.df_code} {d.title} — {new}", name[d.project_id]))
        # test results the owner executed, per run
        per_run: dict[str, list[TestResult]] = defaultdict(list)
        for t in db.scalars(select(TestResult).where(TestResult.project_id.in_(pids), TestResult.executed_by_user_id == owner.id,
                                                     TestResult.executed_at >= lo, TestResult.executed_at <= hi)):
            per_run[t.test_run_id].append(t)
        for rid, ts in per_run.items():
            run = db.get(TestRun, rid)
            if run is None or run.deleted_at is not None:
                continue
            counts = defaultdict(int)
            for t in ts:
                counts[t.result] += 1
            text = " · ".join(f"{quality.RESULT_LABEL[k]} {v}" for k, v in counts.items()) + f" (총 {len(ts)}건 수행)"
            when = max(_local(t.executed_at) for t in ts)
            add("ACHIEVEMENT", run.project_id, f"테스트 수행: {run.name}", text, when, {"type": "work", "kind": "TEST", "id": run.id})
            done_rows.append((when.isoformat(), "테스트", f"{run.name} — {text}", name[run.project_id]))
        # meeting-task status changes by the owner
        for h in db.scalars(select(ActionItemHistory).where(ActionItemHistory.changed_by == owner.username, ActionItemHistory.project_id.in_(pids),
                                                            ActionItemHistory.field == "status", ActionItemHistory.created_at >= lo,
                                                            ActionItemHistory.created_at <= hi).order_by(ActionItemHistory.created_at)):
            a = db.get(ActionItem, h.action_item_id)
            if a is None:
                continue
            new = wv._value("TASK", "status", h.new_value, {})
            add("ACHIEVEMENT", a.project_id, f"회의 업무: {a.task}", f"상태 {wv._value('TASK', 'status', h.old_value, {})} → {new}", _local(h.created_at),
                {"type": "work", "kind": "TASK", "id": a.id})
            done_rows.append((_local(h.created_at).isoformat(), "회의 업무", f"{a.task} — {new}", name[a.project_id]))
        # work logs written by the owner
        for lg in db.scalars(select(WorkLog).where(WorkLog.user_id == owner.id, WorkLog.project_id.in_(pids), WorkLog.deleted_at.is_(None),
                                                   WorkLog.created_at >= lo, WorkLog.created_at <= hi).order_by(WorkLog.created_at)):
            text = lg.body + (f" ({lg.ref_path})" if lg.ref_path else "")
            add("ACHIEVEMENT", lg.project_id, f"업무 기록({LOG_LABEL[lg.kind]})", text, _local(lg.created_at), {"type": "work", "kind": lg.object_type, "id": lg.object_id})
            done_rows.append((_local(lg.created_at).isoformat(), "업무 기록", _clip(text, 120), name[lg.project_id]))

    # now: what is assigned to the owner
    items = wv.my_items(db, owner, projects, today)
    horizon = (end + timedelta(days=7)).isoformat()
    plan_rows, issue_seen = [], set()
    for i in items:
        link = {"type": "work", "kind": i["kind"], "id": i["id"]}
        state = f"상태 {i['status_label']}" + (f" · 마감 {i['due']}" if i.get("due") else "") + (f" · 진척 {i['progress']}%" if i.get("progress") is not None else "")
        if i["overdue"] or (i["kind"] == "DEFECT" and i["status"] == "REOPENED") or (i["kind"] == "TASK" and i["status"] == "BLOCKED"):
            add("ISSUE", i["project_id"], f"{KIND_KO.get(i['kind'], i['kind'])}: {i['title']}",
                ("마감 지남 · " if i["overdue"] else "") + state, None, link)
            issue_seen.add(i["id"])
        if i["column"] in ("IN_PROGRESS", "REVIEW"):
            add("ONGOING", i["project_id"], f"{KIND_KO.get(i['kind'], i['kind'])}: {i['title']}", state, None, link)
            plan_rows.append(("진행 중", i["title"], i["status_label"], i.get("due") or "-", name.get(i["project_id"], "")))
        elif i["column"] == "TODO" and (not i.get("due") or i["due"] <= horizon):
            add("PLAN", i["project_id"], f"{KIND_KO.get(i['kind'], i['kind'])}: {i['title']}", state, None, link)
            plan_rows.append(("예정", i["title"], i["status_label"], i.get("due") or "-", name.get(i["project_id"], "")))

    tables = []
    if done_rows:
        tables.append(Table("실적 (기록 기준)", ["일자", "구분", "내용", "프로젝트"], [list(x) for x in sorted(done_rows)]))
    if plan_rows:
        tables.append(Table("진행 중 · 예정", ["구분", "업무", "상태", "마감", "프로젝트"], [list(x) for x in plan_rows]))
    period = str(start) if start == end else f"{start} ~ {end}"
    facts = [f"작성자: {owner.display_name or owner.username}", f"대상 프로젝트: {', '.join(p.name for p in projects) or '없음'}", f"기간: {period}",
             f"작성 기준일: {today.isoformat()}", f"기록된 실적: {sum(1 for s in src if s.kind == 'ACHIEVEMENT')}건", RULES]
    return src, tables, facts


LOG_LABEL = {"COMMENT": "댓글", "WORK": "수행 기록", "CODE_REF": "코드 참조"}
KIND_KO = {"WBS": "WBS", "TASK": "회의 업무", "DEFECT": "결함", "TEST": "테스트 차수"}
_REF = re.compile(r"\s*\[S\d+\]")


def quotable(db: Session, pr: Project, start: date | None, end: date | None, limit: int = 8) -> list[Source]:
    """Submitted personal reports of exactly this project, period overlapping, as records for a PM / PL report
    (their '실적' section, citations removed). Reports covering several projects are not quoted (no mixing)."""
    q = select(Report).where(Report.project_id == pr.id, Report.owner_user_id.is_not(None), Report.status == "FINAL")
    out = []
    for r in db.scalars(q.order_by(Report.period_end.desc())):
        if start and r.period_end and r.period_end < start or end and r.period_start and r.period_start > end:
            continue
        v = db.scalar(select(ReportVersion).where(ReportVersion.report_id == r.id, ReportVersion.version == r.current_version))
        if v is None:
            continue
        done = next((s.get("body", "") for s in v.content.get("sections", []) if s.get("key") == "p_done"), "")
        text = _REF.sub("", done).replace("(근거 없음)", "").strip()
        if not text or text.startswith("- 해당 기간 기록 없음"):
            continue
        period = str(r.period_start) if r.period_start == r.period_end else f"{r.period_start} ~ {r.period_end}"
        out.append(Source("PERSONAL_REPORT", pr.id, pr.name, f"개인 업무보고: {r.assignee or ''} ({period}, 제출됨)", _clip(text, 450),
                          r.period_end.isoformat() if r.period_end else None, {"type": "report", "report_id": r.id}))
        if len(out) >= limit:
            break
    return out
