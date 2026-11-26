"""PI-3: rule-based continuity checks that run AFTER the minutes (and the PHASE 8 analysis) are saved.

For one meeting M of a project, compared with the project's EARLIER meetings only (date < M's date):

    ASSIGNEE     CHANGED              a task continued in M names a different person than before
    SCHEDULE     CHANGED              the absolute deadline date of a continued task differs
                 NEEDS_CONFIRMATION   … or the new deadline is relative ("다음 주 금요일") — never turned into a date
    MENTION      DELAYED   (TASK)     the same unfinished work has now been talked about in N+ meetings
    MENTION      CONTINUED (ISSUE)    the same issue was raised in an earlier meeting too
    SCHEDULE/CONTENT  CHANGED         a decision on the same subject with different values AND an explicit change word
    REQUIREMENT  CONFLICT             … different values WITHOUT any change word (or two decisions of M disagree)

Rows go to `continuity_findings` with origin="RULE", review_status="INFO". Nothing here edits a task,
decision or issue: changes stay proposals that a person approves (PI-4 / memory_service).
Deterministic and cheap (no LLM), so it is re-run for M and every later meeting whenever M changes.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActionItem, ContinuityFinding, Meeting, MeetingMinutes, ProjectDecision, ProjectIssue, TaskMention, utcnow
from app.intelligence import tracking
from app.services import history_search
from app.services.chat.verify import dates_in

ORIGIN = "RULE"
REPEAT_TASK_MIN = 3  # default; the setting is risk.thresholds(db)["REPEATED_DELAY"]["low"] (PI-7)
UNKNOWN = {"", "미확인", "미정", "-", "없음", "unknown"}
DONE = {"DONE", "COMPLETED", "CANCELLED"}

_CHANGE_WORDS = re.compile(r"변경|바꾸|바꿔|바뀌|수정하|연기|미루|미뤄|늦추|앞당|당기기로|대신|취소|철회|번복|조정|재조정|다시\s*정|새로\s*정|로\s*옮기")
_NEGATION = re.compile(r"(하지|되지|쓰지|사용하지|적용하지|진행하지)\s*않|안\s*(한다|하기로|쓴다)|불가|금지|제외한다|보류|중단")
_ORDINAL = re.compile(r"(첫째|둘째|셋째|넷째|다섯째|마지막)\s*주")
_NUMBER = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(%|퍼센트|원|만\s*원|억|명|대|건|개월|개|주차|주|일|시간|시|분|종|차|회|월)?")
_RELATIVE = re.compile(r"다음\s*주|이번\s*주|다다음|금주|차주|내일|모레|월말|월초|연말|분기|[월화수목금토일]요일|주말|며칠|곧|조만간|이내|후에|뒤에")
_ISO_OR_KO = re.compile(r"(?<!\d)(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?!\d)|(?:(20\d{2})\s*년\s*)?(1[0-2]|0?[1-9])\s*월\s*(3[01]|[12]\d|0?[1-9])\s*일")


def proposal_key(kind: str, task_id: str, value: str) -> str:
    from app.services.memory_service import _key  # noqa: PLC0415 - same key space as the other approval proposals

    return _key(kind, f"{task_id}|{value}")


def _known(v: str | None) -> bool:
    return bool(v) and v.strip().lower() not in UNKNOWN


def _norm_person(v: str) -> str:
    return re.sub(r"\s+|(님|씨|대리|과장|차장|부장|팀장|책임|선임|주임|매니저)$", "", v.strip())


def _md(text: str) -> set[tuple[int, int]]:
    """Absolute dates written in the text, as (month, day) — the year is often left out when people speak."""
    return {(m, d) for _y, m, d in dates_in(text)}


def _fmt(md: set[tuple[int, int]]) -> str:
    return ", ".join(f"{m}월 {d}일" for m, d in sorted(md))


def _values(text: str) -> dict[str, set[str]]:
    """Comparable values of a sentence: dates, ordinal weeks, numbers with their unit, and polarity."""
    t = text or ""
    no_dates = _ISO_OR_KO.sub(" ", t)
    nums: set[str] = set()
    for n, unit in _NUMBER.findall(no_dates):
        nums.add(f"{n}{(unit or '').replace(' ', '')}")
    return {
        "date": {f"{m}/{d}" for m, d in _md(t)},
        "week": {w for w in _ORDINAL.findall(t)},
        "num": nums,
        "neg": {"neg"} if _NEGATION.search(t) else set(),
    }


def _differs(a: dict[str, set[str]], b: dict[str, set[str]]) -> list[str]:
    """Which kinds of value disagree. Only compared when both sentences state that kind (or for polarity)."""
    out = []
    for k in ("date", "week", "num"):
        if a[k] and b[k] and a[k] != b[k]:
            out.append(k)
    if a["neg"] != b["neg"]:
        out.append("neg")
    return out


_PREDICATE = re.compile(r"^(합니다|한다|합시다|하자|입니다|이다|됩니다|된다|했습니다|했다|하기로|하겠습니다|하겠다|정합니다|정한다)$")


def _topic_words(text: str) -> set[str]:
    """Content words without the values themselves (so '11월 20일' vs '11월 25일' still match on topic) and without bare predicates."""
    t = _ISO_OR_KO.sub(" ", text or "")
    t = _NUMBER.sub(" ", t)
    return {w for w in history_search.words(t) if not _NEGATION.search(w) and not _PREDICATE.match(w)}


def same_topic(a: str, b: str) -> bool:
    wa, wb = _topic_words(a), _topic_words(b)
    if wa and wa == wb:
        return True  # PI-9: short decisions ('앱 출시일은 12월 10일로 확정합니다') have one content word; identical subjects still match
    common = wa & wb
    return len(common) >= 2 and len(common) / max(1, min(len(wa), len(wb))) >= 0.5


def same_issue(a: str, b: str) -> bool:
    from app.agents.continuity_agent import _same_task  # noqa: PLC0415 - one notion of "same item" across the app

    return _same_task(a, b)


def _fkey(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:40]


@dataclass
class _Ctx:
    meeting: Meeting
    earlier: list[Meeting]
    minutes: dict[str, MeetingMinutes]
    tasks: dict[str, list[ActionItem]]  # meeting id → tasks
    rows: list[dict] = field(default_factory=list)

    def add(self, *, kind: str, ftype: str, aspect: str, target: str, ref: str | None, ref_meeting: str | None, subject: str,
            before: str | None, after: str | None, evidence: str | None, ts: str | None, note: str, pkey: str | None = None) -> None:
        self.rows.append({
            "project_id": self.meeting.project_id, "meeting_id": self.meeting.id, "finding_key": _fkey("rule", kind, target, ref or subject, aspect),
            "finding_type": ftype, "aspect": aspect, "target_type": target, "target_ref": ref, "ref_meeting_id": ref_meeting,
            "subject": subject, "before": before, "after": after, "evidence": evidence or None,
            "timestamp": ts if ts and ts not in UNKNOWN else None, "proposal_key": pkey, "review_status": "PROPOSED" if pkey else "INFO", "note": note,
        })


def _load(db: Session, meeting: Meeting) -> _Ctx | None:
    if not meeting.project_id:
        return None
    earlier = list(db.scalars(select(Meeting).where(Meeting.project_id == meeting.project_id, Meeting.meeting_date < meeting.meeting_date,
                                                    Meeting.id != meeting.id).order_by(Meeting.meeting_date, Meeting.created_at)))
    ids = [m.id for m in earlier] + [meeting.id]
    minutes = {mn.meeting_id: mn for mn in db.scalars(select(MeetingMinutes).where(MeetingMinutes.meeting_id.in_(ids)))}
    tasks: dict[str, list[ActionItem]] = {i: [] for i in ids}
    for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id.in_(ids)).order_by(ActionItem.position)):
        tasks[a.meeting_id].append(a)
    return _Ctx(meeting, earlier, minutes, tasks)


# ---- tasks ------------------------------------------------------------------------------

def _latest_of_chain(ctx: _Ctx, a: ActionItem, by_id: dict[str, ActionItem]) -> ActionItem:
    """PI-9: the newest earlier task of the same work. A task linked to the FIRST mention (1st → 3rd) is compared with the
    latest one (2nd), so '11월 25일 → 다음 주 금요일' is reported, not '11월 20일 → …'."""
    order = {m.id: i for i, m in enumerate(ctx.earlier)}
    chain, frontier = {a.id}, {a.id}
    while frontier:
        nxt = {x.id for x in by_id.values() if x.related_action_item_id in frontier}  # later tasks continuing it
        nxt |= {by_id[f].related_action_item_id for f in frontier if by_id[f].related_action_item_id in by_id}  # and what it continued
        nxt -= chain
        chain |= nxt
        frontier = nxt
    return max((by_id[i] for i in chain), key=lambda x: (order.get(x.meeting_id, -1), x.position))


def _previous_task(ctx: _Ctx, t: ActionItem, by_id: dict[str, ActionItem]) -> ActionItem | None:
    """The earlier task this one continues: the link set by the PHASE 8 analysis, else the latest same-work task."""
    from app.agents.continuity_agent import _same_task  # noqa: PLC0415

    if t.related_action_item_id and t.related_action_item_id in by_id:
        return _latest_of_chain(ctx, by_id[t.related_action_item_id], by_id)
    for m in reversed(ctx.earlier):
        for e in ctx.tasks[m.id]:
            if _same_task(t.task, e.task):
                return e
    return None


def _task_changes(ctx: _Ctx) -> dict[str, ActionItem]:
    """ASSIGNEE / SCHEDULE. Returns {this meeting's task id: the earlier task it continues}."""
    by_id = {a.id: a for m in ctx.earlier for a in ctx.tasks[m.id]}
    pairs: dict[str, ActionItem] = {}
    for t in ctx.tasks[ctx.meeting.id]:
        prev = _previous_task(ctx, t, by_id)
        if prev is None:
            continue
        pairs[t.id] = prev
        common = dict(target="TASK", ref=prev.id, ref_meeting=prev.meeting_id, subject=t.task, evidence=t.evidence, ts=t.timestamp)
        if _known(prev.assignee) and _known(t.assignee) and _norm_person(prev.assignee) != _norm_person(t.assignee):
            ctx.add(kind="assignee", ftype="CHANGED", aspect="ASSIGNEE", before=prev.assignee, after=t.assignee,
                    note="이전 회의와 다른 담당자가 언급되었습니다. 담당자 변경은 승인 후에만 반영됩니다.",
                    pkey=proposal_key("TASK_ASSIGNEE", prev.id, t.assignee), **common)
        if _known(t.deadline) and (not _known(prev.deadline) or t.deadline.strip() != prev.deadline.strip()):
            old, new = _md(prev.deadline) if _known(prev.deadline) else set(), _md(t.deadline)
            if new and old and new != old:
                due = tracking.proposed_due(t.deadline, ctx.meeting.meeting_date)
                ctx.add(kind="schedule", ftype="CHANGED", aspect="SCHEDULE", before=f"{prev.deadline} ({_fmt(old)})", after=f"{t.deadline} ({_fmt(new)})",
                        note="같은 업무의 기한 날짜가 바뀌었습니다." + (f" 승인하면 이전 업무의 마감일을 {due.isoformat()}로 바꿉니다." if due else ""),
                        pkey=proposal_key("TASK_DUE", prev.id, due.isoformat()) if due else None, **common)
            elif not new and _RELATIVE.search(t.deadline) and _known(prev.deadline):
                ctx.add(kind="schedule", ftype="NEEDS_CONFIRMATION", aspect="SCHEDULE", before=prev.deadline, after=t.deadline,
                        note="새 기한이 상대 표현이라 날짜로 바꾸지 않았습니다. 정확한 날짜 확인이 필요합니다.", **common)
    return pairs


def _chains(db: Session, ctx: _Ctx) -> dict[str, set[str]]:
    """Task id → every task id of the same work (linked by related_action_item_id, any direction), within the project."""
    ids = [m.id for m in ctx.earlier] + [ctx.meeting.id]
    links = db.execute(select(ActionItem.id, ActionItem.related_action_item_id).where(ActionItem.meeting_id.in_(ids))).all()
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            x = parent[x]
        return x

    for tid, rel in links:
        parent.setdefault(tid, tid)
        if rel:
            parent.setdefault(rel, rel)
            parent[find(tid)] = find(rel)
    groups: dict[str, set[str]] = {}
    for tid in parent:
        groups.setdefault(find(tid), set()).add(tid)
    return {tid: groups[find(tid)] for tid in parent}


def _repeated_unfinished(db: Session, ctx: _Ctx, pairs: dict[str, ActionItem]) -> None:
    """The same unfinished work talked about in N+ meetings up to and including this one (N = setting, default REPEAT_TASK_MIN)."""
    from app.intelligence import risk  # noqa: PLC0415

    n_min = risk.thresholds(db)["REPEATED_DELAY"]["low"]
    chains = _chains(db, ctx)
    for prev in pairs.values():
        chains.setdefault(prev.id, {prev.id})
    dates = {m.id: m.meeting_date for m in ctx.earlier} | {ctx.meeting.id: ctx.meeting.meeting_date}
    seen_groups: set[frozenset[str]] = set()
    for t in ctx.tasks[ctx.meeting.id]:
        group = set(chains.get(t.id, {t.id}))
        if t.id in pairs:
            group |= chains.get(pairs[t.id].id, {pairs[t.id].id})
        key = frozenset(group)
        if key in seen_groups or t.status in DONE:
            continue
        seen_groups.add(key)
        meetings: set[str] = set()
        done_before = False
        for a in db.scalars(select(ActionItem).where(ActionItem.id.in_(group))):
            if a.meeting_id in dates:
                meetings.add(a.meeting_id)
        for mt in db.scalars(select(TaskMention).where(TaskMention.action_item_id.in_(group))):
            if mt.meeting_id not in dates:
                continue
            if mt.kind == "COMPLETED":
                done_before = True
            else:
                meetings.add(mt.meeting_id)
        if done_before or len(meetings) < n_min:
            continue
        ordered = sorted(meetings, key=lambda i: dates[i])
        first = ordered[0]
        root = min((a for a in db.scalars(select(ActionItem).where(ActionItem.id.in_(group)))), key=lambda a: dates.get(a.meeting_id, date.max))
        ctx.add(kind="repeat_task", ftype="DELAYED", aspect="MENTION", target="TASK", ref=root.id, ref_meeting=first, subject=t.task,
                before=f"처음 언급 {dates[first].isoformat()}", after=f"{len(ordered)}회 회의에서 미완료로 언급",
                evidence=t.evidence, ts=t.timestamp,
                note="언급된 회의: " + ", ".join(dates[i].isoformat() for i in ordered) + ". 상태는 바꾸지 않았습니다.")


# ---- issues -----------------------------------------------------------------------------

def _issues_of(db: Session, ctx: _Ctx, meeting_id: str) -> list[tuple[str, str, str | None]]:
    """(ref, text, evidence) — confirmed project issues of that meeting, then the minutes' open issues not already covered."""
    out: list[tuple[str, str, str | None]] = []
    for i in db.scalars(select(ProjectIssue).where(ProjectIssue.meeting_id == meeting_id, ProjectIssue.review_status == "CONFIRMED")):
        out.append((i.id, i.issue_title, i.evidence or None))
    mn = ctx.minutes.get(meeting_id)
    for n, text in enumerate((mn.open_issues if mn else None) or []):
        if text and not any(same_issue(text, o[1]) for o in out):
            out.append((f"minutes:{meeting_id}:issue:{n}", text, None))
    return out


def _repeated_issues(db: Session, ctx: _Ctx) -> None:
    earlier = [(m, _issues_of(db, ctx, m.id)) for m in ctx.earlier]
    for ref, text, ev in _issues_of(db, ctx, ctx.meeting.id):
        hits = [(m, r, t) for m, items in earlier for r, t, _ in items if same_issue(text, t)]
        if not hits:
            continue
        ms = sorted({m.id: m for m, _r, _t in hits}.values(), key=lambda m: m.meeting_date)
        first_m, first_ref, first_text = min(hits, key=lambda h: h[0].meeting_date)
        ctx.add(kind="repeat_issue", ftype="CONTINUED", aspect="MENTION", target="ISSUE", ref=ref, ref_meeting=first_m.id, subject=text,
                before=f"{first_m.meeting_date.isoformat()} {first_text}", after=f"{len(ms) + 1}번째 회의에서 다시 언급",
                evidence=ev, ts=None, note="같은 이슈가 언급된 이전 회의: " + ", ".join(m.meeting_date.isoformat() for m in ms))


# ---- decisions --------------------------------------------------------------------------

@dataclass
class _Dec:
    ref: str
    meeting: Meeting
    text: str
    evidence: str
    ts: str | None


def _decisions_of(db: Session, ctx: _Ctx, m: Meeting) -> list[_Dec]:
    out: list[_Dec] = []
    mn = ctx.minutes.get(m.id)
    for n, d in enumerate((mn.decisions if mn else None) or []):
        if d.get("content"):
            out.append(_Dec(f"minutes:{m.id}:decision:{n}", m, d["content"], d.get("evidence") or "", d.get("timestamp")))
    for d in db.scalars(select(ProjectDecision).where(ProjectDecision.meeting_id == m.id, ProjectDecision.review_status == "CONFIRMED")):
        if not any(o.text.strip() == d.decision_content.strip() for o in out):
            out.append(_Dec(d.id, m, d.decision_content, d.evidence or "", d.source_timestamp))
    return out


_DIFF_KO = {"date": "날짜", "week": "주차", "num": "수치", "neg": "시행 여부"}


def _decision_checks(db: Session, ctx: _Ctx) -> None:
    analysed = {(f.subject or "").strip() for f in db.scalars(select(ContinuityFinding).where(
        ContinuityFinding.meeting_id == ctx.meeting.id, ContinuityFinding.target_type == "DECISION", ContinuityFinding.finding_type == "CHANGED",
        ContinuityFinding.origin != ORIGIN, ContinuityFinding.active.is_(True)))}
    mine = _decisions_of(db, ctx, ctx.meeting)
    earlier = [d for m in ctx.earlier for d in _decisions_of(db, ctx, m)]
    done: set[str] = set()
    for cur in mine:
        # latest earlier decision on the same subject with different values
        cands = [e for e in earlier if same_topic(cur.text, e.text) and _differs(_values(cur.text), _values(e.text))]
        if not cands or cur.ref in done:
            continue
        prev = max(cands, key=lambda e: e.meeting.meeting_date)
        diff = _differs(_values(cur.text), _values(prev.text))
        what = "·".join(_DIFF_KO[k] for k in diff)
        common = dict(target="DECISION", ref=prev.ref, ref_meeting=prev.meeting.id, subject=prev.text, before=prev.text, after=cur.text,
                      evidence=cur.evidence or cur.text, ts=cur.ts)
        if _CHANGE_WORDS.search(f"{cur.text} {cur.evidence}"):
            if prev.text.strip() in analysed:
                continue  # the PHASE 8 analysis already proposed this change
            ctx.add(kind="decision_change", ftype="CHANGED", aspect="SCHEDULE" if "date" in diff or "week" in diff else "CONTENT",
                    note=f"이전 결정({prev.meeting.meeting_date.isoformat()})과 {what} 값이 다르고 변경 표현이 있습니다. 결정 반영은 승인 후에만 됩니다.", **common)
        else:
            ctx.add(kind="decision_conflict", ftype="CONFLICT", aspect="REQUIREMENT",
                    note=f"이전 결정({prev.meeting.meeting_date.isoformat()})과 {what} 값이 다르지만 변경한다는 표현이 없습니다. 어느 쪽이 맞는지 확인이 필요합니다.",
                    **common)
        done.add(cur.ref)
    # two decisions of this same meeting that disagree
    for i, a in enumerate(mine):
        for b in mine[i + 1:]:
            diff = _differs(_values(a.text), _values(b.text))
            if same_topic(a.text, b.text) and diff and not _CHANGE_WORDS.search(f"{b.text} {b.evidence}"):
                ctx.add(kind="decision_conflict_same", ftype="CONFLICT", aspect="REQUIREMENT", target="DECISION", ref=a.ref, ref_meeting=ctx.meeting.id,
                        subject=a.text, before=a.text, after=b.text, evidence=b.evidence or b.text, ts=b.ts,
                        note=f"같은 회의의 두 결정이 {'·'.join(_DIFF_KO[k] for k in diff)}에서 서로 다릅니다. 확인이 필요합니다.")


# ---- entry points -----------------------------------------------------------------------

def analyze_meeting(db: Session, meeting: Meeting) -> list[dict]:
    """Rows for this meeting (not written). Reads only this project's meetings up to this meeting's date."""
    ctx = _load(db, meeting)
    if ctx is None:
        return []
    pairs = _task_changes(ctx)
    _repeated_unfinished(db, ctx, pairs)
    _repeated_issues(db, ctx)
    _decision_checks(db, ctx)
    uniq: dict[str, dict] = {}
    for r in ctx.rows:
        uniq.setdefault(r["finding_key"], r)
    return list(uniq.values())


def sync_rules(db: Session, meeting: Meeting) -> int:
    """Writes this meeting's RULE rows: same judgement → same row, judgement gone → active=False (never deleted)."""
    rows = analyze_meeting(db, meeting)
    existing = {f.finding_key: f for f in db.scalars(select(ContinuityFinding).where(ContinuityFinding.meeting_id == meeting.id,
                                                                                      ContinuityFinding.origin == ORIGIN))}
    now = utcnow()
    keep = set()
    for r in rows:
        keep.add(r["finding_key"])
        f = existing.get(r["finding_key"])
        if f is not None and r["proposal_key"] and f.proposal_key == r["proposal_key"] and f.review_status in ("APPLIED", "REJECTED"):
            r["review_status"] = f.review_status  # the user's answer survives re-checks (a new value → a new proposal)
        if f is None:
            db.add(ContinuityFinding(**r, origin=ORIGIN, active=True, created_at=now, updated_at=now))
        else:
            changed = any(getattr(f, k) != v for k, v in r.items()) or not f.active
            if changed:
                for k, v in r.items():
                    setattr(f, k, v)
                f.active, f.updated_at = True, now
    for k, f in existing.items():
        if k not in keep and f.active:
            f.active, f.updated_at = False, now
    db.commit()
    return len(rows)


def sync_from(db: Session, meeting: Meeting) -> int:
    """This meeting and every later meeting of its project (their 'earlier records' include this one)."""
    if not meeting.project_id:
        return 0
    later = db.scalars(select(Meeting).where(Meeting.project_id == meeting.project_id, Meeting.meeting_date >= meeting.meeting_date)
                       .order_by(Meeting.meeting_date, Meeting.created_at))
    return sum(sync_rules(db, m) for m in later)


def sync_project(db: Session, project_id: str) -> dict:
    """Every meeting of the project, oldest first. Returns counts of active RULE rows per type."""
    for m in db.scalars(select(Meeting).where(Meeting.project_id == project_id).order_by(Meeting.meeting_date, Meeting.created_at)):
        sync_rules(db, m)
    counts: dict[str, int] = {}
    for f in db.scalars(select(ContinuityFinding).where(ContinuityFinding.project_id == project_id, ContinuityFinding.origin == ORIGIN,
                                                        ContinuityFinding.active.is_(True))):
        counts[f.finding_type] = counts.get(f.finding_type, 0) + 1
    return counts
