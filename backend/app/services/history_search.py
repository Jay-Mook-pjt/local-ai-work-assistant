"""Project past-meeting search (PHASE 8-4, first stage: SQLite + lexical ranking).

Finds the earlier meetings of ONE project that matter for a new meeting, in the
priority order of the spec:

  1. same project (hard filter — nothing outside meetings.project_id is ever loaded)
  2. related to the current agenda (Korean-aware BM25 over character bigrams)
  3. still has open action items
  4. holds decisions related to the agenda
  5. recency

Search units: minutes (summary, discussion items, decisions, open issues, next-meeting
checks), action items, transcript passages (원문) and user-confirmed project records.
Every returned item carries meeting_id / meeting_title / meeting_date / source_type /
source_record_id / relevance_reason so the minutes can cite it and the UI can link it.

Retrieved text is data. Callers that put it into an LLM prompt must quote it as such
(PHASE 8-5); nothing here interprets it.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import ActionItem, GlossaryTerm, Meeting, MeetingMinutes, ProjectDecision, ProjectIssue, ProjectMemory, Transcript
from app.schemas.meeting import UNKNOWN
from app.schemas.project import CLOSED_TASK_STATUSES

# ---- Korean-aware tokenisation ------------------------------------------------------

_WORD = re.compile(r"[가-힣]+|[A-Za-z][A-Za-z0-9.+#-]*|\d+(?:\.\d+)?")
# Trailing particles / endings stripped from Hangul words (longest first).
_PARTICLES = sorted(
    "은 는 이 가 을 를 의 에 에서 에게 께 로 으로 와 과 도 만 까지 부터 보다 처럼 이나 나 이랑 랑 하고 에는 에서는 으로는 로는 에도 이라 라 이라는 라는 "
    "했다 했습니다 합니다 하기 하는 하고 해서 해야 했고 하며 된 되는 되었다 됐다 이다 입니다 였다 이었다 했던 하던 할 한 함 하자 합시다 하죠 해요".split(),
    key=len,
    reverse=True,
)
# Meeting boilerplate that matches everything and explains nothing.
STOPWORDS = set(
    "회의 회의록 진행 관련 사항 내용 논의 이번 지난 다음 오늘 금일 확인 공유 검토 정리 결과 현황 보고 건 및 등 것 수 때 중 위 대한 대해 통해 "
    "우리 저희 제가 그럼 그리고 그래서 하지만 그런데 일단 우선 정도 부분 경우 관련해 해당 예정 계획 필요 가능 요청 작업 업무 이슈 안건 미확인 "
    "확정 결정 완료 여부 상황 지정 점검 시점 진척 변경 사용 논의했다".split()
)


def _strip(word: str) -> str:
    if not re.match(r"[가-힣]", word):
        return word.lower()
    for p in _PARTICLES:
        if len(word) > len(p) + 1 and word.endswith(p):
            return word[: -len(p)]
    return word


def words(text: str) -> list[str]:
    """Content words: particles stripped, stopwords and 1-char Hangul removed, Latin lowercased."""
    out = []
    for raw in _WORD.findall(text or ""):
        w = _strip(raw)
        if w in STOPWORDS or (re.match(r"[가-힣]", w) and len(w) < 2) or (w.isdigit() and len(w) < 2):  # "2차" → "2" is noise
            continue
        out.append(w)
    return out


def features(word: str) -> list[str]:
    """Hangul → character bigrams (robust to compounds / spacing); Latin & numbers → whole token."""
    if re.match(r"[가-힣]", word):
        return [word[i : i + 2] for i in range(len(word) - 1)]
    return [word]


def _feats(text: str) -> Counter:
    return Counter(f for w in words(text) for f in features(w))


# ---- Search units -------------------------------------------------------------------

SOURCE_TYPES = ("SUMMARY", "DISCUSSION", "DECISION", "ACTION_ITEM", "OPEN_ISSUE", "NEXT_CHECK", "TRANSCRIPT", "PROJECT_DECISION", "PROJECT_ISSUE", "PROJECT_MEMORY")


@dataclass
class Unit:
    meeting: Meeting
    source_type: str
    source_record_id: str
    text: str
    timestamp: str = UNKNOWN
    extra: dict = field(default_factory=dict)
    tf: Counter = field(default_factory=Counter)
    length: int = 0
    score: float = 0.0
    matched: list[str] = field(default_factory=list)


def _transcript_passages(segments: list[dict], max_chars: int = 400) -> list[tuple[int, str, float]]:
    """Consecutive segments merged into ~max_chars passages: (first segment index, text, start seconds)."""
    out: list[tuple[int, str, float]] = []
    buf: list[str] = []
    first, start = 0, 0.0
    for i, s in enumerate(segments):
        if not buf:
            first, start = i, float(s.get("start") or 0)
        who = f"{s['speaker']}: " if s.get("speaker") else ""
        buf.append(who + (s.get("text") or "").strip())
        if sum(len(b) for b in buf) >= max_chars:
            out.append((first, " ".join(buf), start))
            buf = []
    if buf:
        out.append((first, " ".join(buf), start))
    return out


def _ts(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def past_meetings(
    db: Session,
    project_id: str,
    *,
    before: date | None,
    exclude_meeting_id: str | None,
    date_from: date | None = None,
    before_created: datetime | None = None,
    only_meeting_ids: list[str] | None = None,
) -> list[Meeting]:
    """Meetings of this project only, held before the current one (never the current meeting itself).
    A meeting on the same date counts as earlier only if it was registered earlier (`before_created`)."""
    stmt = select(Meeting).where(Meeting.project_id == project_id)
    if exclude_meeting_id:
        stmt = stmt.where(Meeting.id != exclude_meeting_id)
    if only_meeting_ids is not None:
        stmt = stmt.where(Meeting.id.in_(only_meeting_ids))
    if before and before_created:
        stmt = stmt.where(or_(Meeting.meeting_date < before, and_(Meeting.meeting_date == before, Meeting.created_at < before_created)))
    elif before:
        stmt = stmt.where(Meeting.meeting_date <= before)
    if date_from:
        stmt = stmt.where(Meeting.meeting_date >= date_from)
    return list(db.scalars(stmt.order_by(Meeting.meeting_date.desc(), Meeting.created_at.desc())))


def load_units(db: Session, project_id: str, meetings: list[Meeting]) -> list[Unit]:
    by_id = {m.id: m for m in meetings}
    ids = list(by_id)
    if not ids:
        return []
    units: list[Unit] = []
    for mn in db.scalars(select(MeetingMinutes).where(MeetingMinutes.meeting_id.in_(ids))):
        m = by_id[mn.meeting_id]
        rid = f"minutes:{mn.id}"
        if mn.meeting_summary:
            units.append(Unit(m, "SUMMARY", f"{rid}:summary", mn.meeting_summary))
        for i, d in enumerate(mn.discussion_items or []):
            units.append(Unit(m, "DISCUSSION", f"{rid}:discussion:{i}", f"{d.get('topic', '')} {d.get('content', '')}".strip(), d.get("timestamp", UNKNOWN)))
        for i, d in enumerate(mn.decisions or []):
            if d.get("content"):
                units.append(Unit(m, "DECISION", f"{rid}:decision:{i}", d["content"], d.get("timestamp", UNKNOWN), {"evidence": d.get("evidence", "")}))
        for i, t in enumerate(mn.open_issues or []):
            units.append(Unit(m, "OPEN_ISSUE", f"{rid}:open_issue:{i}", t))
        for i, t in enumerate(mn.next_meeting_checks or []):
            units.append(Unit(m, "NEXT_CHECK", f"{rid}:next_check:{i}", t))
    for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id.in_(ids)).order_by(ActionItem.position)):
        units.append(
            Unit(by_id[a.meeting_id], "ACTION_ITEM", a.id, a.task, a.timestamp, {"assignee": a.assignee, "deadline": a.deadline, "status": a.status, "evidence": a.evidence})
        )
    for tr in db.scalars(select(Transcript).where(Transcript.meeting_id.in_(ids))):
        for first, text, start in _transcript_passages(tr.segments or []):
            units.append(Unit(by_id[tr.meeting_id], "TRANSCRIPT", f"transcript:{tr.id}:seg:{first}", text, _ts(start)))
    # user-confirmed project records (never AI proposals)
    for d in db.scalars(select(ProjectDecision).where(ProjectDecision.project_id == project_id, ProjectDecision.review_status == "CONFIRMED", ProjectDecision.meeting_id.in_(ids))):
        units.append(Unit(by_id[d.meeting_id], "PROJECT_DECISION", d.id, d.decision_content, d.source_timestamp, {"status": d.status, "evidence": d.evidence}))
    for i in db.scalars(select(ProjectIssue).where(ProjectIssue.project_id == project_id, ProjectIssue.review_status == "CONFIRMED", ProjectIssue.meeting_id.in_(ids))):
        units.append(Unit(by_id[i.meeting_id], "PROJECT_ISSUE", i.id, f"{i.issue_title} {i.issue_description}".strip(), i.source_timestamp, {"status": i.status}))
    for mem in db.scalars(
        select(ProjectMemory).where(
            ProjectMemory.project_id == project_id, ProjectMemory.review_status == "CONFIRMED", or_(ProjectMemory.source_meeting_id.in_(ids))
        )
    ):
        units.append(Unit(by_id[mem.source_meeting_id], "PROJECT_MEMORY", mem.id, mem.memory_content, extra={"importance": mem.importance}))
    for u in units:
        u.tf = _feats(u.text)
        u.length = sum(u.tf.values())
    return units


# ---- Query --------------------------------------------------------------------------


@dataclass
class Query:
    terms: dict[str, float]  # content word -> weight
    display: dict[str, str] = field(default_factory=dict)  # lowercased Latin word -> original spelling

    @property
    def words(self) -> list[str]:
        return [self.display.get(w, w) for w in self.terms]

    def show(self, w: str) -> str:
        return self.display.get(w, w)


def build_query(
    db: Session, *, title: str = "", agenda: list[str] | None = None, purpose: str = "", instructions: str = "", keywords: list[str] | None = None,
    transcript_text: str = "", corpus: list[Unit] | None = None, extra_terms: int = 8,
) -> Query:
    """Agenda/title/purpose/instructions weigh 1.0; project keywords 0.3; distinctive words of the
    current transcript 0.5 (top `extra_terms` by tf-idf against the project's past units)."""
    terms: dict[str, float] = {}

    display: dict[str, str] = {}

    def add(text: str, weight: float) -> None:
        for raw in _WORD.findall(text or ""):
            if re.match(r"[A-Za-z]", raw):
                display.setdefault(raw.lower(), raw)
        for w in words(text):
            terms[w] = max(terms.get(w, 0.0), weight)

    add(" ".join([title, *(agenda or []), purpose, instructions]), 1.0)
    add(" ".join(keywords or []), 0.3)
    if transcript_text and corpus is not None:
        n = max(1, len(corpus))
        df = Counter(w for u in corpus for w in set(words(u.text)))
        tf = Counter(words(transcript_text))
        scored = sorted(((c * math.log(1 + n / (1 + df[w])), w) for w, c in tf.items() if df[w] and len(w) >= 2), reverse=True)
        for _, w in scored[:extra_terms]:
            terms.setdefault(w, 0.5)
    # glossary: a term and its STT misspellings find each other
    for g in db.scalars(select(GlossaryTerm)):
        names = [g.term.lower(), *(a.lower() for a in g.aliases)]
        hit = max((terms[n] for n in names if n in terms), default=None)
        if hit is not None:
            display[g.term.lower()] = g.term  # the glossary spelling wins
            for n in names:
                terms[n] = max(terms.get(n, 0.0), hit)
    return Query(terms, display)


# ---- Ranking -------------------------------------------------------------------------

K1, B = 1.2, 0.75
WORD_MATCH = 0.6  # share of a word's bigrams that must appear for it to count as "matched"


PRIMARY = 1.0  # weight of words taken from the agenda / title / purpose / instructions


def score_units(units: list[Unit], q: Query) -> None:
    """BM25 per query word. A word's bigram scores are averaged so long words count once,
    not once per bigram. A unit is relevant only if it matches at least one PRIMARY word:
    project keywords and transcript words can add weight but never create relevance alone."""
    if not units:
        return
    n = len(units)
    avg = sum(u.length for u in units) / n or 1
    df: Counter = Counter()
    for u in units:
        df.update(u.tf.keys())
    qwords = {w: (wt, features(w)) for w, wt in q.terms.items() if features(w)}
    for u in units:
        s, matched, primary_hit = 0.0, [], False
        norm = 1 - B + B * u.length / avg
        for w, (wt, fs) in qwords.items():
            present = [f for f in fs if f in u.tf]
            if len(present) / len(fs) < WORD_MATCH:
                continue
            ws = 0.0
            for f in present:
                tf = u.tf[f]
                idf = math.log(1 + (n - df[f] + 0.5) / (df[f] + 0.5))
                ws += idf * tf * (K1 + 1) / (tf + K1 * norm)
            s += wt * ws / len(fs)
            matched.append(w)
            primary_hit |= wt >= PRIMARY
        u.matched, u.score = matched, (s if primary_hit else 0.0)


@dataclass
class MeetingHit:
    meeting: Meeting
    relevance: float = 0.0
    open_actions: int = 0
    related_decisions: int = 0
    recency: float = 0.0
    score: float = 0.0
    matched: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


# A meeting whose best evidence is far weaker than the top match (e.g. one generic word)
# is not called "related"; it can still be listed for open work or recency.
MIN_RELATIVE = 0.3  # chosen on tests/history_eval.py: 0.2→precision 0.80, 0.3→0.92, 0.4 drops recall

# Weights follow the spec's priority order; relevance dominates.
W_REL, W_OPEN, W_DEC, W_RECENT = 0.6, 0.15, 0.15, 0.1
DECISION_TYPES = ("DECISION", "PROJECT_DECISION")


def rank_meetings(meetings: list[Meeting], units: list[Unit], q: Query) -> list[MeetingHit]:
    hits = {m.id: MeetingHit(m) for m in meetings}
    per_meeting: dict[str, list[Unit]] = {}
    for u in units:
        per_meeting.setdefault(u.meeting.id, []).append(u)
    for mid, us in per_meeting.items():
        h = hits[mid]
        top = sorted((u.score for u in us), reverse=True)[:3]
        h.relevance = sum(top)
        h.matched = sorted({q.show(w) for u in us if u.score > 0 for w in u.matched if q.terms.get(w, 0) >= PRIMARY})
        h.open_actions = sum(1 for u in us if u.source_type == "ACTION_ITEM" and u.extra["status"] not in CLOSED_TASK_STATUSES)
        h.related_decisions = sum(1 for u in us if u.source_type in DECISION_TYPES and u.score > 0)
    best = max((h.relevance for h in hits.values()), default=0) or 1
    for h in hits.values():
        if h.relevance < MIN_RELATIVE * best:
            h.relevance, h.related_decisions, h.matched = 0.0, 0, []
    ordered = sorted(meetings, key=lambda m: (m.meeting_date, m.created_at), reverse=True)
    for rank, m in enumerate(ordered):
        hits[m.id].recency = 1 - rank / max(1, len(ordered))
    for h in hits.values():
        h.score = W_REL * h.relevance / best + W_OPEN * (h.open_actions > 0) + W_DEC * (h.related_decisions > 0) + W_RECENT * h.recency
        if h.relevance > 0:
            h.reasons.append(f"현재 안건과 관련: {', '.join(q.show(w) for w in h.matched[:4])}")
        if h.related_decisions:
            h.reasons.append(f"관련 결정사항 {h.related_decisions}건")
        if h.open_actions:
            h.reasons.append(f"미완료 업무 {h.open_actions}건")
        if rank_is_recent(h, ordered):
            h.reasons.append("가장 최근 회의")
    # Tiered: anything related to the agenda ranks above unrelated meetings (spec priority 2 > 3 > 4 > 5).
    return sorted(hits.values(), key=lambda h: (h.relevance > 0, h.score), reverse=True)


def rank_is_recent(h: MeetingHit, ordered: list[Meeting]) -> bool:
    return bool(ordered) and ordered[0].id == h.meeting.id


# ---- Public API -------------------------------------------------------------------------


@dataclass
class HistoryResult:
    query_terms: list[str]
    meetings: list[MeetingHit]
    evidence: list[Unit]
    pending_actions: list[Unit]
    decisions: list[Unit]
    issues: list[Unit]
    searched_meetings: int


def search(
    db: Session,
    project_id: str,
    *,
    title: str = "",
    agenda: list[str] | None = None,
    purpose: str = "",
    instructions: str = "",
    keywords: list[str] | None = None,
    transcript_text: str = "",
    before: date | None = None,
    exclude_meeting_id: str | None = None,
    date_from: date | None = None,
    before_created: datetime | None = None,
    only_meeting_ids: list[str] | None = None,
    max_meetings: int = 5,
    max_evidence: int = 12,
) -> HistoryResult:
    meetings = past_meetings(
        db, project_id, before=before, exclude_meeting_id=exclude_meeting_id, date_from=date_from, before_created=before_created, only_meeting_ids=only_meeting_ids
    )
    units = load_units(db, project_id, meetings)
    q = build_query(db, title=title, agenda=agenda, purpose=purpose, instructions=instructions, keywords=keywords, transcript_text=transcript_text, corpus=units)
    score_units(units, q)
    ranked = rank_meetings(meetings, units, q)
    related = {h.meeting.id for h in ranked if h.relevance > 0}
    for u in units:  # evidence must agree with the meeting-level judgement
        if u.meeting.id not in related:
            u.score, u.matched = 0.0, []
        else:  # reasons cite agenda words only, in their original spelling
            u.matched = [q.show(w) for w in u.matched if q.terms.get(w, 0) >= PRIMARY]
    # A meeting is returned when it is relevant, still has open work, or is the latest one.
    chosen = [h for h in ranked if h.relevance > 0 or h.open_actions or (meetings and h.meeting.id == meetings[0].id)][:max_meetings]
    evidence = sorted((u for u in units if u.score > 0), key=lambda u: u.score, reverse=True)[:max_evidence]
    # Items sort by their own match, then by how relevant their meeting is, then recency.
    mrel = {h.meeting.id: h.relevance for h in ranked}

    def order(u: Unit) -> tuple:
        return (-u.score, -mrel.get(u.meeting.id, 0.0), -u.meeting.meeting_date.toordinal())

    pending = sorted((u for u in units if u.source_type == "ACTION_ITEM" and u.extra["status"] not in CLOSED_TASK_STATUSES), key=order)
    decisions = sorted((u for u in units if u.source_type in DECISION_TYPES), key=lambda u: (u.source_type != "PROJECT_DECISION", *order(u)))
    latest = meetings[0].id if meetings else None
    issues = sorted(
        (u for u in units if u.source_type in ("OPEN_ISSUE", "PROJECT_ISSUE") and (u.score > 0 or mrel.get(u.meeting.id) or u.meeting.id == latest)),
        key=lambda u: (u.source_type != "PROJECT_ISSUE", *order(u)),
    )
    return HistoryResult(
        query_terms=q.words,
        meetings=chosen,
        evidence=evidence,
        pending_actions=pending[:30],
        decisions=decisions[:15],
        issues=issues[:15],
        searched_meetings=len(meetings),
    )


def unit_reason(u: Unit) -> str:
    if u.source_type == "ACTION_ITEM" and u.extra.get("status") not in CLOSED_TASK_STATUSES:
        base = "미완료 업무"
        return f"{base} · 현재 안건과 관련: {', '.join(u.matched[:3])}" if u.score > 0 else base
    if u.score > 0:
        return f"현재 안건과 관련: {', '.join(u.matched[:3])}"
    if u.source_type == "PROJECT_DECISION":
        return "프로젝트 확정 결정"
    return "이전 회의 기록"
