"""Project portfolio (SI-C): one row per project the user may see, built from the same per-project
calculations as the intelligence tab (app.intelligence.overview / risk), so the numbers match it.
Read-only apart from the risk refresh the intelligence tab also does."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import access
from app.intelligence import engine, overview
from app.models import Project, User
from app.services.si import deliverable, project_org, quality, trace_view, wbs

_SEV = {"HIGH": 0, "CRITICAL": 0, "MEDIUM": 1, "LOW": 2}


def _row(db: Session, p: Project, today: date, team: dict) -> dict:
    snap, _ = engine.snapshot(db, p.id, today=today)
    prog = overview._progress(snap, today)  # noqa: SLF001 - same package family, shared on purpose
    tasks = overview._tasks(snap)  # noqa: SLF001
    rep = overview._repeated_issues(snap)  # noqa: SLF001
    rk = overview._risk(db, p.id, today)  # noqa: SLF001 - identical to the intelligence tab (order included)
    open_issues = [i for i in snap["issues"] if i["status"] != "RESOLVED"]
    open_issues.sort(key=lambda i: (_SEV.get((i["severity"] or "").upper(), 3), i["meeting_date"] or ""))
    phases = project_org.phases(db, p.id)
    cur = project_org.current_phase(phases)
    period = prog["period"]
    rate, elapsed = prog["completion_rate"], period["elapsed_rate"] if period else None
    return {
        "id": p.id, "project_code": p.project_code, "name": p.name, "customer_name": p.customer_name, "status": p.status,
        "start_date": p.start_date.isoformat() if p.start_date else None, "end_date": p.end_date.isoformat() if p.end_date else None,
        "closed_at": p.closed_at.isoformat() if p.closed_at else None,
        "pm": team["PM"], "pl": team["PL"], "member_count": team["count"], "manager_text": p.manager or "",
        "phase": {"current": cur.name if cur else None, "total": len(phases), "done": sum(1 for x in phases if x.status == "DONE")},
        "period": period, "completion_rate": rate, "counted_tasks": prog["counted_tasks"], "completed_tasks": prog["completed"],
        # completion behind elapsed time by 20 points or more (only when both are known)
        "behind_schedule": rate is not None and elapsed is not None and elapsed - rate >= 0.2,
        "tasks": {k: tasks[k] for k in ("total", "open", "overdue", "unassigned_open")},
        "meetings_held": prog["meetings_held"], "latest_meeting": prog["latest_meeting"], "days_since_latest": prog["days_since_latest"],
        "next_meeting": prog["next_meeting"],
        "risk": {"overall": rk["overall"], "open": rk["open"], "top": rk["top"][:3]},
        "wbs": wbs.portfolio_summary(db, p.id, today),  # None when the project has no WBS
        "deliverables": _deliverables(db, p.id, today),
        "trace": trace_view.coverage(db, p.id),
        "quality": quality.portfolio_row(db, p.id),
        "issues": {"open": len(open_issues), "repeated_unresolved": sum(1 for r in rep["items"] if not r["resolved"]),
                   "top": [{"id": i["id"], "kind": i["kind"], "content": i["content"], "severity": i["severity"], "meeting_id": i["meeting_id"],
                            "meeting_date": i["meeting_date"]} for i in open_issues[:3]]},
    }


def _deliverables(db: Session, project_id: str, today: date) -> dict:
    g = deliverable.gaps(db, project_id, today)
    return {"total": g["total"], "overdue": len(g["overdue"]), "missing": len(g["missing"]), "required_done": g["required_done"],
            "required_total": g["required_total"]}


def build(db: Session, user: User | None, *, include_archived: bool = False, today: date | None = None) -> dict:
    today = today or date.today()
    q = select(Project).order_by(Project.project_code)
    if not include_archived:
        q = q.where(Project.status != "ARCHIVED")
    vis = access.visible_project_ids(db, user)
    projects = [p for p in db.scalars(q) if vis is None or p.id in vis]
    teams = project_org.leaders(db, [p.id for p in projects])
    rows = [_row(db, p, today, teams[p.id]) for p in projects]
    order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2, "UNDETERMINED": 3, "NONE": 4}
    rows.sort(key=lambda r: (r["status"] in ("COMPLETED", "ARCHIVED"), order.get(r["risk"]["overall"]["level"], 5), -r["tasks"]["overdue"], r["project_code"]))
    active = [r for r in rows if r["status"] not in ("COMPLETED", "ARCHIVED")]
    rated = [r["completion_rate"] for r in active if r["completion_rate"] is not None]
    return {
        "today": today.isoformat(),
        "summary": {
            "projects": len(rows), "active": len(active), "completed": sum(1 for r in rows if r["status"] == "COMPLETED"),
            "by_status": {s: sum(1 for r in rows if r["status"] == s) for s in ("PLANNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED", "ARCHIVED")},
            "risk_high": sum(1 for r in active if r["risk"]["overall"]["level"] == "HIGH"),
            "risk_medium": sum(1 for r in active if r["risk"]["overall"]["level"] == "MEDIUM"),
            "behind_schedule": sum(1 for r in active if r["behind_schedule"]),
            "overdue_tasks": sum(r["tasks"]["overdue"] for r in active), "open_tasks": sum(r["tasks"]["open"] for r in active),
            "open_issues": sum(r["issues"]["open"] for r in active),
            # simple mean over the active projects that have tasks (not weighted by size) — labelled as such on screen
            "avg_completion_rate": round(sum(rated) / len(rated), 3) if rated else None, "rated_projects": len(rated),
        },
        "projects": rows,
    }


def common_issues(db: Session, user: User | None, today: date | None = None) -> dict:
    """SI-H: open issues that look the same (same topic words, app.intelligence.rules.same_topic) in two or more
    projects the user may see. Rule-based, no LLM; archived and completed projects are left out."""
    from app.intelligence import rules  # noqa: PLC0415

    today = today or date.today()
    vis = access.visible_project_ids(db, user)
    projects = [p for p in db.scalars(select(Project).where(Project.status.not_in(("ARCHIVED", "COMPLETED"))).order_by(Project.project_code))
                if vis is None or p.id in vis]
    items = []
    for p in projects:
        snap, _ = engine.snapshot(db, p.id, today=today)
        for i in snap["issues"]:
            if i["status"] != "RESOLVED" and (i["content"] or "").strip():
                items.append({"project_id": p.id, "project_code": p.project_code, "project_name": p.name, "content": i["content"].strip(),
                              "severity": i["severity"], "meeting_id": i["meeting_id"], "meeting_date": i["meeting_date"], "kind": i["kind"]})
    groups: list[list[dict]] = []
    for it in items:
        for gr in groups:
            if any(rules.same_topic(it["content"], x["content"]) for x in gr):
                gr.append(it)
                break
        else:
            groups.append([it])
    out = []
    for gr in groups:
        pids = list(dict.fromkeys(x["project_id"] for x in gr))
        if len(pids) < 2:
            continue
        seen, uniq = set(), []
        for x in gr:  # one line per (project, text)
            k = (x["project_id"], x["content"])
            if k not in seen:
                seen.add(k)
                uniq.append(x)
        out.append({"topic": min((x["content"] for x in gr), key=len), "project_count": len(pids),
                    "projects": [{"id": x["project_id"], "code": x["project_code"], "name": x["project_name"]} for x in {y["project_id"]: y for y in gr}.values()],
                    "items": uniq})
    out.sort(key=lambda g: (-g["project_count"], -len(g["items"])))
    return {"today": today.isoformat(), "projects_compared": len(projects), "groups": out,
            "note": "주제 단어가 같은 미해결 이슈를 묶은 규칙 결과입니다(AI 추정 아님). 볼 수 있는 진행 중 프로젝트만 비교합니다."}
