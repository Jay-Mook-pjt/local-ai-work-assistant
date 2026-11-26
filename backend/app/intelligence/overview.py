"""PI-8: one project's intelligence dashboard — built from what the other screens already show.

Every section says what it is based on (`basis`):
    RECORD   counts and rule results from the DB (the same rules as the tasks / decisions / continuity screens)
    MINUTES  text the local AI wrote into the minutes (the user can edit the minutes)
    AI       an AI estimate (the risk summary: checked before it was kept, shown apart from the record figures)

Read-only: nothing here changes a task, issue or decision. The project snapshot (engine.snapshot) and the
risk signals (risk.refresh) are cached by the project's data fingerprint, so opening the tab is cheap.
"""

from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.intelligence import decisions, engine, risk
from app.models import DecisionThread, MeetingBriefing, RiskSignal

TOP = 5
TOP_SCHEDULE = 10
STATUSES = ("TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED")
BASIS = {"progress": "RECORD", "tasks": "RECORD", "repeated_issues": "RECORD", "decision_changes": "RECORD", "schedule_changes": "RECORD",
         "risk": "RECORD", "risk_summary": "AI", "recent_meetings": "MINUTES", "next_checks": "MINUTES"}
SOURCE_LABEL = {"RULE": "회의 발언(규칙)", "APPROVAL": "승인 반영", "TASKS_SCREEN": "업무 화면 수정"}


def _progress(snap: dict, today: date) -> dict:
    meetings = snap["meetings"]
    held = [m for m in meetings if not m["upcoming"]]
    upcoming = [m for m in meetings if m["upcoming"]]
    latest = held[-1] if held else None
    nxt = upcoming[0] if upcoming else None
    p = snap["project"]
    period = None
    if p["start_date"] and p["end_date"]:
        s, e = date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"])
        total = (e - s).days
        elapsed = min(max((today - s).days, 0), max(total, 0))
        period = {"start": p["start_date"], "end": p["end_date"], "total_days": total, "elapsed_days": elapsed,
                  "remaining_days": (e - today).days, "elapsed_rate": round(elapsed / total, 3) if total > 0 else None}
    tasks = snap["tasks"]
    done = sum(1 for t in tasks if t["display_status"] == "COMPLETED")
    cancelled = sum(1 for t in tasks if t["display_status"] == "CANCELLED")
    base = len(tasks) - cancelled
    brief = lambda m: {"id": m["id"], "title": m["title"], "date": m["date"]} if m else None  # noqa: E731
    return {"status": p["status"], "meetings_total": len(meetings), "meetings_held": len(held), "meetings_upcoming": len(upcoming),
            "first_meeting": brief(held[0]) if held else None, "latest_meeting": brief(latest), "next_meeting": brief(nxt),
            "days_since_latest": (today - date.fromisoformat(latest["date"])).days if latest else None,
            "period": period, "completion_rate": round(done / base, 3) if base > 0 else None, "completed": done, "counted_tasks": base}


def _tasks(snap: dict) -> dict:
    tasks = snap["tasks"]
    by = {s: 0 for s in STATUSES}
    for t in tasks:
        by[t["display_status"]] = by.get(t["display_status"], 0) + 1
    open_ = [t for t in tasks if not t["closed"]]
    overdue = [t for t in open_ if t["is_overdue"]]
    overdue.sort(key=lambda t: (t["due_date"] or "9999", t["meeting_date"]))
    unknown = {"", "미확인", "미정", "-", "없음", "unknown"}
    return {"total": len(tasks), "completed": by["COMPLETED"], "cancelled": by["CANCELLED"], "open": len(open_), "overdue": len(overdue),
            "unassigned_open": sum(1 for t in open_ if (t["assignee"] or "").strip().lower() in unknown), "by_status": by,
            "overdue_items": [{"id": t["id"], "task": t["task"], "assignee": t["assignee"], "due_date": t["due_date"], "deadline": t["deadline"],
                               "meeting_id": t["meeting_id"], "meeting_date": t["meeting_date"]} for t in overdue[:TOP]]}


def _repeated_issues(snap: dict) -> dict:
    """The PI-3 'same issue raised again' results, one entry per issue (first meeting + every later one)."""
    mdate = {m["id"]: m for m in snap["meetings"] if not m["upcoming"]}
    resolved = {i["id"] for i in snap["issues"] if i["status"] == "RESOLVED"}
    groups: dict[tuple, list[dict]] = {}
    for f in snap["findings"]:
        if f["target_type"] == "ISSUE" and f["aspect"] == "MENTION" and f["type"] == "CONTINUED" and f["meeting_id"] in mdate:
            groups.setdefault((f["ref_meeting_id"], f["before"]), []).append(f)
    out = []
    for (first, _before), fs in groups.items():
        fs.sort(key=lambda f: mdate[f["meeting_id"]]["date"])
        ids = list(dict.fromkeys(([first] if first in mdate else []) + [f["meeting_id"] for f in fs]))
        last = fs[-1]
        out.append({"subject": last["subject"], "count": len(ids), "resolved": last["target_ref"] in resolved,
                    "meetings": [{"id": i, "title": mdate[i]["title"], "date": mdate[i]["date"]} for i in ids], "latest_date": mdate[last["meeting_id"]]["date"]})
    out.sort(key=lambda x: x["latest_date"], reverse=True)
    out.sort(key=lambda x: (x["resolved"], -x["count"]))  # unresolved first, then most meetings, then most recent
    return {"total": len(out), "items": out[:TOP]}


def _decision_changes(db: Session, project_id: str, today: date) -> dict:
    threads = list(db.scalars(select(DecisionThread).where(DecisionThread.project_id == project_id, DecisionThread.active.is_(True))))
    events = []
    states: dict[str, int] = {}
    for t in threads:
        states[t.state] = states.get(t.state, 0) + 1
        _items, v = decisions.thread_view(db, t)
        for e in v["events"]:
            if e.get("meeting_date") and e["meeting_date"] <= today.isoformat():
                events.append({"thread_id": t.id, "topic": t.topic, "state": t.state, "state_label": decisions.STATE_LABEL.get(t.state, t.state),
                               "kind": e["kind"], "from": e.get("from"), "to": e["to"], "what": e["what"], "date": e["meeting_date"], "meeting_id": e["meeting_id"]})
    events.sort(key=lambda e: e["date"], reverse=True)
    return {"threads": len(threads), "states": states, "changes": sum(1 for e in events if e["kind"] == "CHANGE"),
            "conflicts": sum(1 for e in events if e["kind"] == "CONFLICT"), "items": events[:TOP]}


def _tidy(v: str | None) -> str | None:
    """'11월 20일 (11월 20일)' → '11월 20일' (the rule result adds the date it read; drop it when it only repeats the words)."""
    m = re.fullmatch(r"(.*?)\s*\((.*)\)", v or "")
    if m and re.sub(r"\s+", "", m.group(1)) == re.sub(r"\s+", "", m.group(2)):
        return m.group(1)
    return v


def _schedule_changes(snap: dict) -> dict:
    mdate = {m["id"]: m for m in snap["meetings"] if not m["upcoming"]}
    tasks = {t["id"]: t for t in snap["tasks"]}
    out = []
    for f in snap["findings"]:
        if f["target_type"] == "TASK" and f["aspect"] == "SCHEDULE" and f["type"] in ("CHANGED", "NEEDS_CONFIRMATION") and f["meeting_id"] in mdate:
            out.append({"task": f["subject"], "task_id": f["target_ref"], "before": _tidy(f["before"]), "after": _tidy(f["after"]), "date": mdate[f["meeting_id"]]["date"],
                        "meeting_id": f["meeting_id"], "kind": f["type"], "source": "RULE", "source_label": SOURCE_LABEL["RULE"]})
    for h in snap["changes"]:
        # a first due date typed on the tasks screen is not a change; one set by approving a spoken change is
        if h["field"] in ("due_date", "deadline") and h["new"] and h["old"] != h["new"] and (h["old"] or h["source"] == "APPROVAL"):
            t = tasks.get(h["task_id"])
            out.append({"task": t["task"] if t else "", "task_id": h["task_id"], "before": h["old"], "after": h["new"], "date": h["at"][:10],
                        "meeting_id": t["meeting_id"] if t else None, "kind": "APPLIED", "source": h["source"],
                        "source_label": SOURCE_LABEL.get(h["source"], h["source"]), "by": h["by"]})
    out.sort(key=lambda x: x["date"], reverse=True)
    return {"total": len(out), "unconfirmed": sum(1 for x in out if x["kind"] == "NEEDS_CONFIRMATION"), "items": out[:TOP_SCHEDULE]}


def _risk(db: Session, project_id: str, today: date) -> dict:
    facts = risk.refresh(db, project_id, today)
    rows = list(db.scalars(select(RiskSignal).where(RiskSignal.project_id == project_id)))
    open_ = sorted((r for r in rows if r.status == "OPEN"), key=lambda r: (-risk.RANK.get(r.level, 0), -int((r.metrics or {}).get("value") or 0)))
    s = risk.stored_summary(db, project_id, rows)
    return {"overall": risk.overall(rows, facts), "judged": facts["judged"], "open": len(open_),
            "top": [{"id": r.id, "type_label": risk.LABEL.get(r.signal_type, r.signal_type), "level": r.level, "level_label": risk.LEVEL_LABEL.get(r.level, r.level),
                     "subject": (r.metrics or {}).get("subject", ""), "summary": r.summary} for r in open_[:TOP]],
            "summary": {k: s[k] for k in ("text", "model", "created_at", "stale")} if s else None}


def _recent_meetings(snap: dict) -> list[dict]:
    held = [m for m in snap["meetings"] if not m["upcoming"]][::-1][:TOP]
    tasks: dict[str, int] = {}
    for t in snap["tasks"]:
        tasks[t["meeting_id"]] = tasks.get(t["meeting_id"], 0) + 1
    decs: dict[str, int] = {}
    for d in snap["decisions"]:
        if d["meeting_id"]:
            decs[d["meeting_id"]] = decs.get(d["meeting_id"], 0) + 1
    return [{"id": m["id"], "title": m["title"], "date": m["date"], "status": m["status"], "has_minutes": m["has_minutes"],
             "summary": (m["summary"] or "")[:300] or None, "tasks": tasks.get(m["id"], 0), "decisions": decs.get(m["id"], 0)} for m in held]


def _next_checks(db: Session, snap: dict, project_id: str, next_meeting: dict | None) -> dict:
    """What to confirm next time: the latest minutes' 'next meeting checks' (MINUTES) + decisions the rules could not settle (RECORD)."""
    held = [m for m in snap["meetings"] if not m["upcoming"]]
    latest = next((m for m in reversed(held) if m["has_minutes"]), None)
    items = [{"text": c, "basis": "MINUTES", "source_label": "최근 회의록", "meeting_id": latest["id"], "date": latest["date"], "link": f"/meetings/{latest['id']}"}
             for c in (latest["next_checks"] if latest else []) if isinstance(c, str) and c.strip()]
    for t in db.scalars(select(DecisionThread).where(DecisionThread.project_id == project_id, DecisionThread.active.is_(True),
                                                     DecisionThread.state.in_(("CONFLICT", "UNSETTLED")))):
        _items, v = decisions.thread_view(db, t)
        for n in v["needs"][:1]:
            items.append({"text": f"{t.topic[:80]} — {n}", "basis": "RECORD", "source_label": "결정 흐름(규칙)", "meeting_id": t.latest_meeting_id, "date": None,
                          "link": f"/decisions?view=threads&project={project_id}"})
    briefing = None
    if next_meeting:
        b = db.scalar(select(MeetingBriefing).where(MeetingBriefing.project_id == project_id, MeetingBriefing.meeting_id == next_meeting["id"])
                      .order_by(MeetingBriefing.created_at.desc()).limit(1))
        briefing = {"id": b.id, "status": b.status} if b else None
    return {"from_meeting": {"id": latest["id"], "title": latest["title"], "date": latest["date"]} if latest else None, "items": items, "next_briefing": briefing}


def build(db: Session, project_id: str, today: date | None = None) -> dict:
    today = today or date.today()
    snap, from_cache = engine.snapshot(db, project_id, today=today)
    engine.cached(db, project_id, "decision_threads", lambda: decisions.rebuild(db, project_id), today=today)
    progress = _progress(snap, today)
    return {
        "project": snap["project"], "today": today.isoformat(), "basis": BASIS, "snapshot_cached": from_cache,
        "progress": progress, "tasks": _tasks(snap), "repeated_issues": _repeated_issues(snap),
        "decision_changes": _decision_changes(db, project_id, today), "schedule_changes": _schedule_changes(snap),
        "risk": _risk(db, project_id, today), "recent_meetings": _recent_meetings(snap),
        "next_checks": _next_checks(db, snap, project_id, progress["next_meeting"]),
    }
