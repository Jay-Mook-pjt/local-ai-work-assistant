"""PI-7: project risk signals — found by rules in the project's own records, never predicted.

Seven signals, each with a measured value (meetings / changes / days) and thresholds the user can
change in the settings screen (app_settings "risk_thresholds"):

    REPEATED_ISSUE          the same issue raised in N meetings            (PI-3 RULE findings CONTINUED·MENTION)
    REPEATED_RESCHEDULE     the same work's schedule changed N times       (PI-3 RULE findings SCHEDULE + manual due-date edits)
    LONG_OPEN               work still not done N days after it came up    (tasks, linked across meetings)
    NO_ASSIGNEE             work without a named person for N days
    LONG_UNDECIDED          an open issue / an unconfirmed decision kept N days (issues, PI-5 decision threads)
    REPEATED_DELAY          the same unfinished work talked about in N meetings (PI-3 RULE findings DELAYED·MENTION)
    CONFLICTING_REQUIREMENT decisions that disagree without a change word, unresolved for N days (PI-5 thread state CONFLICT)
    SCHEDULE_DELAY          a WBS task past its planned end by N days, not done (SI-D; a record, so it is judged
                            even before `min_meetings` meetings are held)
    DELIVERABLE_OVERDUE     a deliverable N days past its due date, not approved / submitted (SI-H)
    DELIVERABLE_MISSING     a required deliverable type not registered N days after its phase began (SI-H)
    TRACE_GAP               an approved requirement nothing implements, N days after its approval (SI-H)

value ≥ low → LOW, ≥ medium → MEDIUM, ≥ high → HIGH. '판단 보류' (UNDETERMINED) instead of a level when the
evidence is not enough: fewer held meetings than `min_meetings`, records that contradict each other
(talked about as done but still open), or only uncertain events (relative deadlines, unknown certainty).

Signals are stored in `risk_signals` (OPEN / GONE when no longer found / DISMISSED by the user — never
deleted). Nothing here changes a task, issue or decision. The local LLM may write ONE summary sentence
block on request; it is checked (only given numbers, cited signals, no predictive wording) before it is kept.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ActionItem,
    ActionItemHistory,
    BackgroundJob,
    ContinuityFinding,
    DecisionThread,
    DecisionThreadItem,
    IntelCache,
    Meeting,
    ProjectIssue,
    RiskSignal,
    TaskMention,
    utcnow,
)
from app.services import background_jobs, llm_service, prompt_service, settings_service
from app.services.task import CLOSED

log = logging.getLogger(__name__)

SETTING = "risk_thresholds"
TYPES = ("REPEATED_ISSUE", "REPEATED_RESCHEDULE", "LONG_OPEN", "NO_ASSIGNEE", "LONG_UNDECIDED", "REPEATED_DELAY", "CONFLICTING_REQUIREMENT", "SCHEDULE_DELAY",
         "DELIVERABLE_OVERDUE", "DELIVERABLE_MISSING", "TRACE_GAP")
# measured on dates and records, not on meetings: not held back by min_meetings
RECORD_TYPES = {"SCHEDULE_DELAY", "DELIVERABLE_OVERDUE", "DELIVERABLE_MISSING", "TRACE_GAP"}
LABEL = {"REPEATED_ISSUE": "동일 이슈 반복", "REPEATED_RESCHEDULE": "일정 반복 변경", "LONG_OPEN": "장기 미완료", "NO_ASSIGNEE": "담당자 미지정",
         "LONG_UNDECIDED": "미결 사항 장기 유지", "REPEATED_DELAY": "같은 업무 반복 지연", "CONFLICTING_REQUIREMENT": "상충 요구사항",
         "SCHEDULE_DELAY": "WBS 일정 지연", "DELIVERABLE_OVERDUE": "산출물 제출 지연", "DELIVERABLE_MISSING": "필수 산출물 누락",
         "TRACE_GAP": "구현 연결 없는 요구사항"}
UNIT = {"REPEATED_ISSUE": "회", "REPEATED_RESCHEDULE": "회", "LONG_OPEN": "일", "NO_ASSIGNEE": "일", "LONG_UNDECIDED": "일", "REPEATED_DELAY": "회",
        "CONFLICTING_REQUIREMENT": "일", "SCHEDULE_DELAY": "일", "DELIVERABLE_OVERDUE": "일", "DELIVERABLE_MISSING": "일", "TRACE_GAP": "일"}
MEASURE = {"REPEATED_ISSUE": "언급된 회의 수", "REPEATED_RESCHEDULE": "일정 변경 횟수", "LONG_OPEN": "처음 언급 후 지난 날", "NO_ASSIGNEE": "담당자 없이 지난 날",
           "LONG_UNDECIDED": "미결로 지난 날", "REPEATED_DELAY": "미완료로 언급된 회의 수", "CONFLICTING_REQUIREMENT": "충돌 후 지난 날",
           "SCHEDULE_DELAY": "계획 종료일이 지난 날", "DELIVERABLE_OVERDUE": "제출 예정일이 지난 날", "DELIVERABLE_MISSING": "단계가 시작된 뒤 지난 날",
           "TRACE_GAP": "승인된 뒤 지난 날"}
DEFAULTS: dict = {
    "min_meetings": 2,
    "REPEATED_ISSUE": {"enabled": True, "low": 2, "medium": 3, "high": 4},
    "REPEATED_RESCHEDULE": {"enabled": True, "low": 2, "medium": 3, "high": 4},
    "LONG_OPEN": {"enabled": True, "low": 14, "medium": 30, "high": 60},
    "NO_ASSIGNEE": {"enabled": True, "low": 0, "medium": 7, "high": 14},
    "LONG_UNDECIDED": {"enabled": True, "low": 14, "medium": 30, "high": 60},
    "REPEATED_DELAY": {"enabled": True, "low": 3, "medium": 4, "high": 5},
    "CONFLICTING_REQUIREMENT": {"enabled": True, "low": 0, "medium": 7, "high": 14},
    "SCHEDULE_DELAY": {"enabled": True, "low": 1, "medium": 7, "high": 14},
    "DELIVERABLE_OVERDUE": {"enabled": True, "low": 1, "medium": 7, "high": 14},
    "DELIVERABLE_MISSING": {"enabled": True, "low": 0, "medium": 14, "high": 30},
    "TRACE_GAP": {"enabled": True, "low": 7, "medium": 14, "high": 30},
}
COUNT_TYPES = {"REPEATED_ISSUE", "REPEATED_RESCHEDULE", "REPEATED_DELAY"}  # a repetition needs at least 2
MAX_VALUE = 365
LEVELS = ("LOW", "MEDIUM", "HIGH")
RANK = {"UNDETERMINED": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
LEVEL_LABEL = {"LOW": "낮음", "MEDIUM": "보통", "HIGH": "높음", "UNDETERMINED": "판단 보류", "NONE": "신호 없음"}
UNKNOWN_WORDS = {"", "미확인", "미정", "-", "없음", "unknown", "담당자 미정", "미지정"}
STATUS = ("OPEN", "GONE", "DISMISSED")


class RiskError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


# ---- thresholds (settings) ---------------------------------------------------------------------------------

def validate(raw: dict) -> dict:
    """Defaults merged with `raw`; raises ValueError (Korean) on a bad value."""
    if not isinstance(raw, dict):
        raise ValueError("기준값 형식이 올바르지 않습니다.")
    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"알 수 없는 항목입니다: {', '.join(sorted(unknown))}")
    out: dict = {"min_meetings": raw.get("min_meetings", DEFAULTS["min_meetings"])}
    mm = out["min_meetings"]
    if not isinstance(mm, int) or isinstance(mm, bool) or not 1 <= mm <= 20:
        raise ValueError("판단에 필요한 최소 회의 수는 1~20 사이 정수여야 합니다.")
    for t in TYPES:
        cur = dict(DEFAULTS[t]) | dict(raw.get(t) or {})
        if set(cur) - {"enabled", "low", "medium", "high"}:
            raise ValueError(f"{LABEL[t]}: 알 수 없는 항목이 있습니다.")
        if not isinstance(cur["enabled"], bool):
            raise ValueError(f"{LABEL[t]}: 사용 여부는 참/거짓이어야 합니다.")
        nums = [cur[k] for k in LEVELS_KEYS]
        if any(not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= MAX_VALUE for n in nums):
            raise ValueError(f"{LABEL[t]}: 기준값은 0~{MAX_VALUE} 사이 정수여야 합니다.")
        if not nums[0] <= nums[1] <= nums[2]:
            raise ValueError(f"{LABEL[t]}: 낮음 ≤ 보통 ≤ 높음 순서여야 합니다.")
        if t in COUNT_TYPES and nums[0] < 2:
            raise ValueError(f"{LABEL[t]}: 반복은 2{UNIT[t]} 이상부터 셉니다.")
        out[t] = cur
    return out


LEVELS_KEYS = ("low", "medium", "high")


def thresholds(db: Session) -> dict:
    raw = settings_service.get(db, SETTING)
    if not raw:
        return validate({})
    try:
        return validate(json.loads(raw))
    except (ValueError, TypeError):
        log.warning("Stored risk thresholds are invalid; using defaults")
        return validate({})


def thresholds_hash(t: dict) -> str:
    return hashlib.sha1(json.dumps(t, sort_keys=True).encode()).hexdigest()[:12]


def save_thresholds(db: Session, raw: dict) -> tuple[dict, dict]:
    """(old, new). The cached risk result is keyed by the thresholds too (see _extra), so the next view uses the new values."""
    old = thresholds(db)
    new = validate(raw)
    settings_service.set_value(db, SETTING, json.dumps(new, sort_keys=True))
    return old, new


def level_of(value: int, t: dict) -> str | None:
    if value >= t["high"]:
        return "HIGH"
    if value >= t["medium"]:
        return "MEDIUM"
    if value >= t["low"]:
        return "LOW"
    return None


# ---- detection ------------------------------------------------------------------------------------------------

@dataclass
class Sig:
    type: str
    target_type: str
    target_ref: str
    subject: str
    value: int
    summary: str
    evidence: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    undetermined: str | None = None  # why no level is given
    link: str | None = None

    @property
    def key(self) -> str:
        return f"{self.type}:{hashlib.sha1(self.target_ref.encode()).hexdigest()[:24]}"


def _known(v: str | None) -> bool:
    return bool(v) and v.strip().lower() not in UNKNOWN_WORDS


def _ev(meeting: Meeting | None, text: str | None, ts: str | None = None) -> dict:
    return {"meeting_id": meeting.id if meeting else None, "meeting_title": meeting.title if meeting else None,
            "date": meeting.meeting_date.isoformat() if meeting else None, "text": (text or "")[:400], "timestamp": ts if ts and ts != "미확인" else None}


@dataclass
class _Data:
    project_id: str
    today: date
    meetings: dict[str, Meeting]
    held: list[Meeting]
    tasks: dict[str, ActionItem]
    chains: list[list[ActionItem]]  # each: tasks of the same work, oldest meeting first
    chain_of: dict[str, int]
    findings: list[ContinuityFinding]


def _load(db: Session, project_id: str, today: date) -> _Data:
    meetings = {m.id: m for m in db.scalars(select(Meeting).where(Meeting.project_id == project_id).order_by(Meeting.meeting_date, Meeting.created_at))}
    held = [m for m in meetings.values() if m.meeting_date <= today]
    tasks = {a.id: a for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id.in_(list(meetings)))) } if meetings else {}
    parent = {tid: tid for tid in tasks}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a in tasks.values():
        if a.related_action_item_id and a.related_action_item_id in tasks:  # links never cross projects
            parent[find(a.id)] = find(a.related_action_item_id)
    groups: dict[str, list[ActionItem]] = {}
    for a in tasks.values():
        groups.setdefault(find(a.id), []).append(a)
    chains = [sorted(g, key=lambda a: (meetings[a.meeting_id].meeting_date, meetings[a.meeting_id].created_at, a.position)) for g in groups.values()]
    chain_of = {a.id: i for i, g in enumerate(chains) for a in g}
    findings = list(db.scalars(select(ContinuityFinding).where(ContinuityFinding.project_id == project_id, ContinuityFinding.origin == "RULE",
                                                               ContinuityFinding.active.is_(True)).order_by(ContinuityFinding.created_at)))
    return _Data(project_id, today, meetings, held, tasks, chains, chain_of, findings)


def _held_chain(d: _Data, chain: list[ActionItem]) -> list[ActionItem]:
    return [a for a in chain if d.meetings[a.meeting_id].meeting_date <= d.today]


def _task_signals(db: Session, d: _Data, t: dict) -> list[Sig]:
    out: list[Sig] = []
    ids = list(d.tasks)
    done_mentions: dict[int, Meeting] = {}
    for mt in db.scalars(select(TaskMention).where(TaskMention.action_item_id.in_(ids), TaskMention.kind == "COMPLETED")) if ids else []:
        if mt.action_item_id in d.chain_of and mt.meeting_id in d.meetings and d.meetings[mt.meeting_id].meeting_date <= d.today:
            done_mentions[d.chain_of[mt.action_item_id]] = d.meetings[mt.meeting_id]
    manual: dict[int, list[ActionItemHistory]] = {}
    for h in db.scalars(select(ActionItemHistory).where(ActionItemHistory.action_item_id.in_(ids), ActionItemHistory.field == "due_date",
                                                        ActionItemHistory.source != "APPROVAL")) if ids else []:
        if h.old_value and h.new_value and h.action_item_id in d.chain_of:  # setting a first due date is not a reschedule
            manual.setdefault(d.chain_of[h.action_item_id], []).append(h)
    sched: dict[int, dict[str, ContinuityFinding]] = {}
    delayed: dict[int, tuple[int, ContinuityFinding]] = {}
    for f in d.findings:
        if f.target_type != "TASK" or f.target_ref not in d.chain_of or f.meeting_id not in d.meetings or d.meetings[f.meeting_id].meeting_date > d.today:
            continue  # only meetings already held
        ci = d.chain_of[f.target_ref]
        if f.aspect == "SCHEDULE" and f.finding_type in ("CHANGED", "NEEDS_CONFIRMATION"):
            sched.setdefault(ci, {})[f.meeting_id] = f  # one change per meeting
        elif f.aspect == "MENTION" and f.finding_type == "DELAYED":
            m = re.match(r"(\d+)회", f.after or "")
            if m and int(m.group(1)) > delayed.get(ci, (0, f))[0]:
                delayed[ci] = (int(m.group(1)), f)

    for ci, chain in enumerate(d.chains):
        held = _held_chain(d, chain)
        if not held:
            continue
        latest, first = held[-1], held[0]
        if latest.status in CLOSED:
            continue
        start = d.meetings[first.meeting_id]
        days = (d.today - start.meeting_date).days
        ref = first.id
        link = f"/meetings/{latest.meeting_id}"
        contradiction = None
        if ci in done_mentions:
            dm = done_mentions[ci]
            contradiction = f"{dm.meeting_date.isoformat()} 회의에서 완료로 언급되었지만 업무 상태는 아직 미완료입니다. 상태 확인이 필요합니다."
        ev = [_ev(d.meetings[a.meeting_id], a.evidence or a.task, a.timestamp) for a in held]
        base = {"start": start.meeting_date.isoformat(), "meetings": len({a.meeting_id for a in held}), "status": latest.status}

        if t["LONG_OPEN"]["enabled"]:
            due = latest.due_date
            over = (d.today - due).days if due and due < d.today else 0
            s = f"{start.meeting_date.isoformat()}에 처음 나온 업무가 {days}일째 완료되지 않았습니다." + (f" 마감일({due.isoformat()})이 {over}일 지났습니다." if over else "")
            out.append(Sig("LONG_OPEN", "TASK", ref, latest.task, days, s, ev, base | {"days": days, "due_date": due.isoformat() if due else None, "overdue_days": over},
                           contradiction, link))
        if t["NO_ASSIGNEE"]["enabled"] and not any(_known(a.assignee) for a in held):
            out.append(Sig("NO_ASSIGNEE", "TASK", ref, latest.task, days, f"담당자가 정해지지 않은 채 {days}일이 지났습니다.", ev, base | {"days": days},
                           contradiction, link))
        if t["REPEATED_RESCHEDULE"]["enabled"] and (ci in sched or ci in manual):
            fs = sorted(sched.get(ci, {}).values(), key=lambda f: d.meetings[f.meeting_id].meeting_date)
            sure = sum(1 for f in fs if f.finding_type == "CHANGED") + len(manual.get(ci, []))
            unsure = sum(1 for f in fs if f.finding_type == "NEEDS_CONFIRMATION")
            n = sure + unsure
            sev = [_ev(d.meetings[f.meeting_id], f"{f.before} → {f.after}" + (" (상대 표현, 확인 필요)" if f.finding_type == "NEEDS_CONFIRMATION" else ""), f.timestamp)
                   for f in fs] + [{"meeting_id": None, "meeting_title": "업무 화면에서 직접 수정", "date": h.created_at.date().isoformat(),
                                    "text": f"마감일 {h.old_value} → {h.new_value} ({h.changed_by})", "timestamp": None} for h in manual.get(ci, [])]
            why = None
            if sure < t["REPEATED_RESCHEDULE"]["low"] <= n:
                why = f"변경 {n}회 중 {unsure}회는 상대 표현(예: 다음 주)이라 실제로 날짜가 바뀌었는지 확인되지 않았습니다."
            s = f"같은 업무의 일정이 {n}회 바뀌었습니다." + (f" 그중 {unsure}회는 확인이 필요한 상대 표현입니다." if unsure else "")
            out.append(Sig("REPEATED_RESCHEDULE", "TASK", ref, latest.task, n, s, sev, base | {"changes": n, "confirmed_changes": sure, "unsure_changes": unsure},
                           why or contradiction, link))
        if t["REPEATED_DELAY"]["enabled"] and ci in delayed:
            n, f = delayed[ci]
            out.append(Sig("REPEATED_DELAY", "TASK", ref, latest.task, n, f"같은 업무가 {n}회 회의에서 미완료로 언급되었습니다.",
                           ev, base | {"mentioned_meetings": n, "note": f.note},
                           contradiction, link))
    return out


def _issue_signals(db: Session, d: _Data, t: dict) -> list[Sig]:
    out: list[Sig] = []
    pid = d.project_id
    issues = {i.id: i for i in db.scalars(select(ProjectIssue).where(ProjectIssue.project_id == pid, ProjectIssue.review_status == "CONFIRMED"))}
    if t["REPEATED_ISSUE"]["enabled"]:
        groups: dict[tuple, list[ContinuityFinding]] = {}
        for f in d.findings:
            if f.target_type == "ISSUE" and f.aspect == "MENTION" and f.finding_type == "CONTINUED" and f.meeting_id in d.meetings \
                    and d.meetings[f.meeting_id].meeting_date <= d.today:
                groups.setdefault((f.ref_meeting_id, f.before), []).append(f)
        for (first_id, before), fs in groups.items():
            fs.sort(key=lambda f: d.meetings[f.meeting_id].meeting_date)
            last = fs[-1]
            if last.target_ref in issues and issues[last.target_ref].status == "RESOLVED":
                continue
            ms = {f.meeting_id for f in fs} | ({first_id} if first_id else set())
            first = d.meetings.get(first_id or "")
            ev = ([_ev(first, (before or "").split(" ", 1)[-1])] if first else []) + [_ev(d.meetings[f.meeting_id], f.evidence or f.subject, f.timestamp) for f in fs]
            n = len(ms)
            out.append(Sig("REPEATED_ISSUE", "ISSUE", f"{first_id}|{before}", last.subject or "", n, f"같은 이슈가 {n}회 회의에서 언급되었습니다.", ev,
                           {"meetings": n, "first": first.meeting_date.isoformat() if first else None}, None, f"/meetings/{last.meeting_id}"))
    if t["LONG_UNDECIDED"]["enabled"]:
        continued = {i.related_issue_id for i in issues.values() if i.related_issue_id}
        for i in issues.values():
            if i.id in continued or i.status not in ("OPEN", "ON_HOLD", "UNKNOWN"):
                continue  # a later issue continues it (that one carries the signal) / being worked on or resolved
            root, seen = i, {i.id}
            while root.related_issue_id and root.related_issue_id in issues and root.related_issue_id not in seen:
                root = issues[root.related_issue_id]
                seen.add(root.id)
            m0 = d.meetings.get(root.meeting_id or "")
            if m0 is not None and m0.meeting_date > d.today:
                continue
            start = m0.meeting_date if m0 else (root.created_at.date() if root.created_at else d.today)
            days = (d.today - start).days
            why = "이슈 상태가 '미확인'이라 해결 여부를 알 수 없습니다." if i.status == "UNKNOWN" else None
            out.append(Sig("LONG_UNDECIDED", "ISSUE", i.id, i.issue_title, days, f"미결 이슈가 {days}일째 해결되지 않았습니다.",
                           [_ev(d.meetings.get(x.meeting_id or ""), x.evidence or x.issue_title, x.source_timestamp) for x in sorted(
                               (issues[s] for s in seen), key=lambda x: x.created_at or utcnow())],
                           {"days": days, "start": start.isoformat(), "status": i.status, "kind": "ISSUE"}, why, f"/issues?project={pid}"))
    return out


def _decision_signals(db: Session, d: _Data, t: dict) -> list[Sig]:
    from app.intelligence import decisions  # noqa: PLC0415

    out: list[Sig] = []
    link = f"/decisions?view=threads&project={d.project_id}"
    for th in db.scalars(select(DecisionThread).where(DecisionThread.project_id == d.project_id, DecisionThread.active.is_(True))):
        items = [i for i in db.scalars(select(DecisionThreadItem).where(DecisionThreadItem.thread_id == th.id).order_by(DecisionThreadItem.position))
                 if i.meeting_date and i.meeting_date <= d.today]
        if not items:
            continue
        ev = [_ev(d.meetings.get(i.meeting_id or ""), i.evidence or i.content, i.timestamp) for i in items]
        label = decisions.STATE_LABEL.get(th.state, th.state)
        if th.state == "CONFLICT" and t["CONFLICTING_REQUIREMENT"]["enabled"]:
            last = items[-1]
            days = (d.today - last.meeting_date).days
            out.append(Sig("CONFLICTING_REQUIREMENT", "DECISION", th.id, th.topic, days,
                           f"{last.meeting_date.isoformat()} 결정이 이전 결정과 값이 다르지만 변경한다는 표현이 없습니다. {days}일째 정리되지 않았습니다.",
                           ev, {"days": days, "since": last.meeting_date.isoformat(), "state": th.state}, None, link))
        elif th.state in ("PROPOSED", "DEFERRED", "UNSETTLED") and t["LONG_UNDECIDED"]["enabled"]:
            days = (d.today - items[0].meeting_date).days
            why = "결정 문장만으로 확정 여부를 알 수 없습니다. 결정 흐름에서 확정 여부를 지정하면 판단합니다." if th.state == "UNSETTLED" else None
            out.append(Sig("LONG_UNDECIDED", "DECISION", th.id, th.topic, days, f"'{label}' 상태의 결정이 {days}일째 확정되지 않았습니다.", ev,
                           {"days": days, "start": items[0].meeting_date.isoformat(), "state": th.state, "kind": "DECISION"}, why, link))
    return out


def _wbs_signals(db: Session, d: _Data, t: dict) -> list[Sig]:
    """SI-D: WBS tasks / milestones past their planned end and not done (app.services.si.wbs decides 'overdue')."""
    if not t["SCHEDULE_DELAY"]["enabled"]:
        return []
    from app.services.si import wbs  # noqa: PLC0415

    out = []
    for n, days in wbs.overdue_leaves(db, d.project_id, d.today):
        it = n.item
        what = "마일스톤" if it.kind == "MILESTONE" else "작업"
        text = f"WBS {n.code} {what} '{it.title}': 계획 종료 {it.planned_end.isoformat()}, 진행률 {round(n.progress)}%, 상태 {wbs.STATUS_LABEL[it.status]}"
        out.append(Sig("SCHEDULE_DELAY", "WBS", it.id, it.title, days,
                       f"WBS {n.code} '{it.title}'의 계획 종료일이 {days}일 지났습니다 (진행률 {round(n.progress)}%).",
                       evidence=[{"meeting_id": None, "meeting_title": None, "date": it.planned_end.isoformat(), "text": text, "timestamp": None}],
                       metrics={"code": n.code, "planned_end": it.planned_end.isoformat(), "progress": round(n.progress)},
                       link=f"/projects/{d.project_id}?tab=wbs"))
    return out


def _si_signals(db: Session, d: _Data, t: dict) -> list[Sig]:
    """SI-H: deliverables (overdue / required ones missing) and approved requirements nothing implements.
    risk_signals.target_type is String(10): DELIV / DELIV_TYPE / REQ."""
    from app.models import ProjectPhase, RequirementVersion  # noqa: PLC0415
    from app.services.si import deliverable, trace_view  # noqa: PLC0415

    out: list[Sig] = []
    pid, today = d.project_id, d.today
    gaps = deliverable.gaps(db, pid, today) if (t["DELIVERABLE_OVERDUE"]["enabled"] or t["DELIVERABLE_MISSING"]["enabled"]) else None
    link = f"/projects/{pid}?tab=deliverables"
    if gaps and t["DELIVERABLE_OVERDUE"]["enabled"]:
        for o in gaps["overdue"]:
            text = f"산출물 '{o['title']}'({o['type_name']}): 제출 예정일 {o['due_date']}, 상태 {o['status_label']}"
            out.append(Sig("DELIVERABLE_OVERDUE", "DELIV", o["id"], o["title"], o["days_overdue"],
                           f"산출물 '{o['title']}'의 제출 예정일이 {o['days_overdue']}일 지났습니다 ({o['status_label']}).",
                           evidence=[{"meeting_id": None, "meeting_title": None, "date": o["due_date"], "text": text, "timestamp": None}],
                           metrics={"due_date": o["due_date"], "required": o["required"]}, link=link))
    if gaps and t["DELIVERABLE_MISSING"]["enabled"]:
        for mi in gaps["missing"]:
            ph = db.get(ProjectPhase, mi["phase_id"])
            began = (ph.actual_start or ph.planned_start) if ph else None
            days = max(0, (today - began).days) if began and began <= today else 0
            text = f"'{mi['phase']}' 단계 시작({began.isoformat() if began else '날짜 미입력'}), 필수 산출물 '{mi['type_name']}' 미등록"
            out.append(Sig("DELIVERABLE_MISSING", "DELIV_TYPE", mi["type_id"], mi["type_name"], days, mi["reason"],
                           evidence=[{"meeting_id": None, "meeting_title": None, "date": began.isoformat() if began else None, "text": text, "timestamp": None}],
                           metrics={"phase": mi["phase"]}, link=link))
    if t["TRACE_GAP"]["enabled"]:
        m = trace_view.matrix(db, pid)
        for g in m["gaps"]["no_development"]:
            approved = db.scalar(select(func.max(RequirementVersion.created_at)).where(RequirementVersion.requirement_id == g["id"]))
            on = approved.astimezone().date() if approved else None  # stored in UTC: the local day it was approved
            days = max(0, (today - on).days) if on else 0
            text = f"요구사항 {g['label']}: 승인 {on.isoformat() if on else '-'}, WBS·업무·산출물 구현 연결 없음"
            out.append(Sig("TRACE_GAP", "REQ", g["id"], g["label"], days, f"요구사항 {g['label']}이(가) 승인된 지 {days}일이 지났지만 구현 연결이 없습니다.",
                           evidence=[{"meeting_id": None, "meeting_title": None, "date": on.isoformat() if on else None, "text": text,
                                      "timestamp": None}], link=f"/projects/{pid}?tab=trace"))
    return out


def detect(db: Session, project_id: str, today: date | None = None) -> tuple[list[tuple[Sig, str]], dict]:
    """[(signal, level)] above the thresholds + facts about the judgement. Writes nothing (but decision threads may be rebuilt)."""
    from app.intelligence import decisions, engine  # noqa: PLC0415

    today = today or date.today()
    engine.cached(db, project_id, "decision_threads", lambda: decisions.rebuild(db, project_id), today=today)
    t = thresholds(db)
    d = _load(db, project_id, today)
    judged = len(d.held) >= t["min_meetings"]
    sigs = _task_signals(db, d, t) + _issue_signals(db, d, t) + _decision_signals(db, d, t) + _wbs_signals(db, d, t) + _si_signals(db, d, t)
    out: list[tuple[Sig, str]] = []
    for s in sigs:
        lv = level_of(s.value, t[s.type])
        if lv is None:
            continue
        if not judged and s.type not in RECORD_TYPES:
            s.undetermined = f"회의 기록이 {len(d.held)}회뿐이라(기준 {t['min_meetings']}회 이상) 위험도를 정하지 않았습니다."
        out.append((s, "UNDETERMINED" if s.undetermined else lv))
    return out, {"judged": judged, "meetings_held": len(d.held), "min_meetings": t["min_meetings"], "today": today.isoformat()}


def sync(db: Session, project_id: str, today: date | None = None) -> dict:
    """Writes the detected signals: same target → same row; no longer found → GONE; DISMISSED stays unless the level rose."""
    found, facts = detect(db, project_id, today)
    from app.intelligence import engine  # noqa: PLC0415

    with engine.project_lock(db, project_id, "risks"):  # SI-M: one writer of the signals at a time (detect() may commit)
        existing = {r.signal_key: r for r in db.scalars(select(RiskSignal).where(RiskSignal.project_id == project_id).execution_options(populate_existing=True))}
        now = utcnow()
        keep: set[str] = set()
        for s, lv in found:
            if s.key in keep:
                continue
            keep.add(s.key)
            metrics = s.metrics | {"value": s.value, "subject": s.subject[:300], "undetermined": s.undetermined, "link": s.link}
            r = existing.get(s.key)
            if r is None:
                db.add(RiskSignal(project_id=project_id, signal_key=s.key, signal_type=s.type, level=lv, target_type=s.target_type, target_ref=s.target_ref[:80],
                                  summary=s.summary, evidence=s.evidence, metrics=metrics, status="OPEN", first_seen=now, last_seen=now))
                continue
            dismissed_rank = (r.metrics or {}).get("dismissed_rank")
            status = r.status
            if status == "GONE":
                status = "OPEN"
            elif status == "DISMISSED" and dismissed_rank is not None and RANK[lv] > dismissed_rank:
                status, dismissed_rank = "OPEN", None  # it got worse after the user dismissed it
            if dismissed_rank is not None and status == "DISMISSED":
                metrics["dismissed_rank"] = dismissed_rank
                metrics["dismissed_by"] = (r.metrics or {}).get("dismissed_by")
            r.level, r.summary, r.evidence, r.metrics, r.status, r.last_seen = lv, s.summary, s.evidence, metrics, status, now
            r.target_type, r.target_ref = s.target_type, s.target_ref[:80]
        for k, r in existing.items():
            if k not in keep and r.status == "OPEN":
                r.status, r.last_seen = "GONE", now
        db.commit()
    return facts


def _extra(db: Session, project_id: str) -> str:
    n, latest = db.execute(select(func.count(), func.max(DecisionThread.updated_at)).where(DecisionThread.project_id == project_id)).one()
    from app.services.si import wbs  # noqa: PLC0415

    return f"{thresholds_hash(thresholds(db))}:{n}:{latest.isoformat() if latest else '-'}:wbs={wbs.state_key(db, project_id)}:si={_si_state(db, project_id)}"


def _si_state(db: Session, project_id: str) -> str:
    """Changes whenever deliverables, phases, requirements or traceability links change (SI-H signals)."""
    from app.models import Deliverable, ProjectPhase, Requirement, TraceabilityLink  # noqa: PLC0415

    parts = []
    for model, cols in ((Deliverable, (Deliverable.updated_at,)), (ProjectPhase, (ProjectPhase.updated_at,)), (Requirement, (Requirement.updated_at,)),
                        (TraceabilityLink, (TraceabilityLink.created_at, TraceabilityLink.decided_at, TraceabilityLink.deleted_at))):
        row = db.execute(select(func.count(), *[func.max(c) for c in cols]).where(model.project_id == project_id)).one()
        parts.append(":".join(str(x) for x in row))
    return "|".join(parts)


def refresh(db: Session, project_id: str, today: date | None = None) -> dict:
    """Re-detects only when the project's records, the thresholds or the decision threads changed (or the day did)."""
    from app.intelligence import decisions, engine  # noqa: PLC0415

    today = today or date.today()
    engine.cached(db, project_id, "decision_threads", lambda: decisions.rebuild(db, project_id), today=today)
    facts, _ = engine.cached(db, project_id, "risks", lambda: sync(db, project_id, today), today=today, extra=_extra(db, project_id))
    return facts


def overall(rows: list[RiskSignal], facts: dict) -> dict:
    """The project's level from its OPEN signals ('판단 보류' signals do not count towards it)."""
    open_ = [r for r in rows if r.status == "OPEN"]
    by = {lv: sum(1 for r in open_ if r.level == lv) for lv in ("HIGH", "MEDIUM", "LOW", "UNDETERMINED")}
    if not facts["judged"] and not (by["HIGH"] or by["MEDIUM"] or by["LOW"]):  # only record-based signals (SCHEDULE_DELAY) can be judged early
        lv = "UNDETERMINED"
        reason = f"회의 기록이 {facts['meetings_held']}회뿐이라 위험도를 정하지 않았습니다. 회의가 {facts['min_meetings']}회 이상 쌓이면 판단합니다."
    elif by["HIGH"]:
        lv, reason = "HIGH", f"'높음' 신호가 {by['HIGH']}건 있습니다."
    elif by["MEDIUM"] or by["LOW"] >= 3:
        lv = "MEDIUM"
        reason = f"'보통' 신호가 {by['MEDIUM']}건 있습니다." if by["MEDIUM"] else f"'낮음' 신호가 {by['LOW']}건 쌓였습니다."
    elif by["LOW"]:
        lv, reason = "LOW", f"'낮음' 신호가 {by['LOW']}건 있습니다."
    elif by["UNDETERMINED"]:
        lv, reason = "UNDETERMINED", f"신호 {by['UNDETERMINED']}건 모두 근거가 부족해 위험도를 정하지 않았습니다."
    else:
        lv, reason = "NONE", "기준값을 넘는 위험 신호가 없습니다."
    if facts["judged"] and by["UNDETERMINED"] and lv != "UNDETERMINED":
        reason += f" 근거가 부족한 '판단 보류' {by['UNDETERMINED']}건은 위험도에 넣지 않았습니다."
    if not facts["judged"] and lv != "UNDETERMINED":
        reason += f" 회의 기록에서 찾는 신호는 회의가 {facts['min_meetings']}회 이상 쌓이면 판단합니다 (지금 {facts['meetings_held']}회)."
    return {"level": lv, "label": LEVEL_LABEL[lv], "reason": reason, "counts": by}


def set_status(db: Session, signal_id: str, status: str, by: str) -> RiskSignal:
    r = db.get(RiskSignal, signal_id)
    if r is None:
        raise RiskError("위험 신호를 찾을 수 없습니다.", 404)
    if status not in ("OPEN", "DISMISSED"):
        raise RiskError("상태는 OPEN 또는 DISMISSED만 지정할 수 있습니다.", 422)
    if r.status == "GONE":
        raise RiskError("더 이상 감지되지 않는 신호입니다.", 409)
    m = dict(r.metrics or {})
    if status == "DISMISSED":
        m["dismissed_rank"], m["dismissed_by"] = RANK.get(r.level, 0), by
    else:
        m.pop("dismissed_rank", None)
        m.pop("dismissed_by", None)
    r.status, r.metrics = status, m
    db.commit()
    return r


# ---- local LLM summary (on request only) -----------------------------------------------------------------

JOB_KIND = "risk_summary"
SUMMARY_KIND = "risk_summary"
MAX_INPUT = 12
# predictive / certain wording about the future is not allowed (the signals describe records, not outcomes)
FORBIDDEN = re.compile(r"것이다|것입니다|겠|예상|전망|예측|확실|틀림없|분명|반드시|불가피|실패할|될\s*것|할\s*것|가능성이\s*높")
_REF = re.compile(r"\[?\bR\d+\b\]?")


class _AISummary(BaseModel):
    summary: str = Field(default="", max_length=800, description="2~3문장")
    refs: list[str] = Field(default_factory=list, description="근거 신호 번호 예: ['R1','R3']")


def signals_hash(rows: list[RiskSignal]) -> str:
    parts = sorted(f"{r.signal_key}:{r.level}:{(r.metrics or {}).get('value')}" for r in rows if r.status == "OPEN")
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:20]


def summary_inputs(rows: list[RiskSignal]) -> list[dict]:
    open_ = sorted((r for r in rows if r.status == "OPEN" and r.level != "UNDETERMINED"), key=lambda r: (-RANK[r.level], r.first_seen))
    return [{"ref": f"R{n}", "id": r.id, "type": LABEL.get(r.signal_type, r.signal_type), "level": LEVEL_LABEL[r.level],
             "subject": (r.metrics or {}).get("subject", ""), "summary": r.summary} for n, r in enumerate(open_[:MAX_INPUT], 1)]


def check_summary(text: str, refs: list[str], inputs: list[dict]) -> tuple[str, list[str]]:
    """(clean text, valid refs) or ValueError with the reason."""
    from app.agents.project_memory_agent import sanitize  # noqa: PLC0415

    known = {i["ref"] for i in inputs}
    good = list(dict.fromkeys(r.strip().strip("[]") for r in refs if r.strip().strip("[]") in known))
    clean = re.sub(r"\s+", " ", _REF.sub("", text or "")).strip()
    clean = re.sub(r"\s+([.,])", r"\1", clean)
    if not clean:
        raise ValueError("요약 문장이 비어 있습니다.")
    if not good:
        raise ValueError("근거 신호 번호가 없습니다.")
    if m := FORBIDDEN.search(clean):
        raise ValueError(f"미래를 단정하거나 예측하는 표현('{m.group(0)}')이 있습니다.")
    pool = " ".join(f"{i['subject']} {i['summary']}" for i in inputs)
    allowed = set(re.findall(r"\d+", pool))
    extra = sorted(set(re.findall(r"\d+", clean)) - allowed)
    if extra:
        raise ValueError(f"신호에 없는 숫자({', '.join(extra)})가 있습니다.")
    return sanitize(clean, 600), good


def write_summary(db: Session, project_id: str, chat=None) -> dict:
    from app.ai import registry  # noqa: PLC0415

    rows = list(db.scalars(select(RiskSignal).where(RiskSignal.project_id == project_id)))
    inputs = summary_inputs(rows)
    if not inputs:
        raise RiskError("요약할 위험 신호가 없습니다.", 409)
    model, _ = settings_service.llm_model(db)
    block = "<signals>\n" + "\n".join(f"[{i['ref']}] {i['type']} | 위험도 {i['level']} | {i['subject'][:120]} | {i['summary']}" for i in inputs) + "\n</signals>"
    call = chat or registry.llm().chat_json
    result, _ = call(system=prompt_service.render("risk_summary"), user=f"{block}\n\n위 신호를 2~3문장으로 요약하고 근거 번호를 refs에 넣으세요.",
                     schema=_AISummary, model=model, purpose="risk_summary")
    text, refs = check_summary(result.summary, result.refs, inputs)
    payload = {"text": text, "refs": [next(i["id"] for i in inputs if i["ref"] == r) for r in refs], "model": model,
               "prompt_version": prompt_service.PROMPT_VERSIONS["risk_summary"], "created_at": utcnow().isoformat()}
    from app.intelligence import engine  # noqa: PLC0415

    engine.store(db, project_id, SUMMARY_KIND, signals_hash(rows), payload)  # SI-M: tolerates a row stored meanwhile
    db.commit()
    return payload


def stored_summary(db: Session, project_id: str, rows: list[RiskSignal]) -> dict | None:
    row = db.scalar(select(IntelCache).where(IntelCache.project_id == project_id, IntelCache.kind == SUMMARY_KIND))
    if row is None:
        return None
    return dict(row.payload) | {"stale": row.fingerprint != signals_hash(rows)}


def latest_job(db: Session, project_id: str) -> BackgroundJob | None:
    return db.scalar(select(BackgroundJob).where(BackgroundJob.kind == JOB_KIND, BackgroundJob.project_id == project_id)
                     .order_by(BackgroundJob.created_at.desc()).limit(1))


def enqueue_summary(db: Session, project_id: str, by: str) -> BackgroundJob:
    rows = list(db.scalars(select(RiskSignal).where(RiskSignal.project_id == project_id)))
    if not summary_inputs(rows):
        raise RiskError("요약할 위험 신호가 없습니다. '판단 보류'나 해제한 신호는 요약하지 않습니다.", 409)
    try:
        return background_jobs.enqueue(db, JOB_KIND, payload={"project_id": project_id}, project_id=project_id, target_type="project",
                                       target_id=project_id, dedupe_key=f"{JOB_KIND}:{project_id}", created_by=by)
    except background_jobs.DuplicateJobError as exc:
        raise RiskError(str(exc), 409) from exc


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    pid = (ctx.job.payload or {}).get("project_id")
    if not pid:
        raise background_jobs.JobFailed("프로젝트가 지정되지 않았습니다.")
    ctx.progress(20, "위험 신호 요약 작성 중")
    try:
        out = write_summary(ctx.db, pid)
    except RiskError as exc:
        raise background_jobs.JobFailed(str(exc)) from exc
    except ValueError as exc:
        raise background_jobs.JobFailed(f"AI 요약이 검증을 통과하지 못해 저장하지 않았습니다: {exc}") from exc
    except llm_service.LLMError as exc:
        raise background_jobs.JobFailed(f"AI 요약을 만들지 못했습니다: {exc}") from exc
    return {"refs": len(out["refs"])}


background_jobs.register(JOB_KIND, run_job)
