"""SI-H: requirement and change-request CANDIDATES from one meeting (MODULE 06 '요구사항·변경 요청 추출 제안').

Run on request from the meeting screen (the meeting pipeline itself is unchanged). The local model reads the
transcript and proposes candidates; each must quote a sentence that really is in the transcript — the quote is
matched back to its segment and the segment's own time is kept as the evidence time. Candidates become
approval requests (REQ_CANDIDATE / CR_CANDIDATE); nothing is created until a PM/PL approves one (they may
edit it first). Approving creates a DRAFT requirement / change request linked to the meeting.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.project_memory_agent import sanitize
from app.models import ActionItem, ApprovalRequest, BackgroundJob, Meeting, Requirement, Transcript
from app.services import background_jobs, llm_service, prompt_service, settings_service
from app.services.si import SIError

log = logging.getLogger(__name__)
JOB_KIND = "meeting_candidates"
PROMPT = "meeting_candidates"
REQ_KIND = "REQ_CANDIDATE"
CR_KIND = "CR_CANDIDATE"
MAX_CHARS = 24000  # transcript text sent to the model
MAX_EACH = 8
_WORD = re.compile(r"[가-힣A-Za-z0-9]{2,}")
REQ_FIELDS = ("title", "description", "acceptance_criteria", "category", "priority")
# deterministic guards on top of the prompt (the model does not always keep its negative rules)
_DATE = re.compile(r"\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}-\d{2}-\d{2}|다음\s*주|이번\s*주|금요일|월말")
_SCHEDULE_WORDS = re.compile(r"일정|기한|마감|오픈일|출시일|확정|담당자")  # not "날짜": date FORMATS are real requirements
_NO_BEFORE = {"", "-", "없음", "미정", "미확인", "해당 없음", "n/a", "none"}
CR_FIELDS = ("title", "cr_type", "reason", "description", "before_text", "after_text")


class _Req(BaseModel):
    title: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=1000)
    category: str = "FUNCTIONAL"
    priority: str = "MEDIUM"
    quote: str = Field(default="", max_length=500)
    timestamp: str = ""


class _Cr(BaseModel):
    title: str = Field(default="", max_length=200)
    cr_type: str = "SCOPE_CHANGE"
    reason: str = Field(default="", max_length=1000)
    before: str = Field(default="", max_length=500)
    after: str = Field(default="", max_length=500)
    quote: str = Field(default="", max_length=500)
    timestamp: str = ""


class _Answer(BaseModel):
    requirements: list[_Req] = Field(default_factory=list, max_length=20)
    change_requests: list[_Cr] = Field(default_factory=list, max_length=20)


def hms(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _norm(t: str) -> str:
    return re.sub(r"[\s.,!?·…'\"“”‘’]+", "", t or "")


def _words(t: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(t or "")}


def find_segment(quote: str, segments: list[dict]) -> dict | None:
    """The transcript segment that contains the quote (punctuation/space-insensitive), or two neighbours that do."""
    q = _norm(quote)
    if len(q) < 6:
        return None
    for s in segments:  # a single segment first: its own time is the evidence time
        if q in _norm(s.get("text", "")):
            return s
    for i, s in enumerate(segments[:-1]):  # a quote split over two segments: where it starts
        if q in _norm(s.get("text", "") + segments[i + 1].get("text", "")):
            return s
    return None


def similar(title: str, existing: list[tuple[str, str]]) -> str | None:
    """Code of the existing requirement whose title is most alike (shared words / all words ≥ 0.6), if any."""
    a = _words(title)
    best, score = None, 0.0
    for code, t in existing:
        b = _words(t)
        if a and b:
            s = len(a & b) / len(a | b)
            if s >= 0.6 and s > score:
                best, score = code, s
    return best


def _segments(db: Session, m: Meeting) -> list[dict]:
    t = db.scalar(select(Transcript).where(Transcript.meeting_id == m.id))
    return list(t.segments or []) if t else []


def _earlier(db: Session, m: Meeting, existing: list[tuple[str, str]], max_items: int = 20) -> str:
    """Decisions of the project's earlier meetings (newest first) and its requirements — so a change to them reads as a change."""
    from app.models import MeetingMinutes  # noqa: PLC0415

    rows = db.execute(select(Meeting, MeetingMinutes).join(MeetingMinutes, MeetingMinutes.meeting_id == Meeting.id).where(
        Meeting.project_id == m.project_id, Meeting.id != m.id, Meeting.meeting_date <= m.meeting_date).order_by(Meeting.meeting_date.desc())).all()
    lines = []
    for mm, mn in rows:
        for d in mn.decisions or []:
            if len(lines) >= max_items:
                break
            lines.append(f"- 결정 ({mm.meeting_date.isoformat()} {sanitize(mm.title, 40)}): {sanitize(d.get('content', ''), 200)}")
    lines += [f"- 요구사항 {code}: {sanitize(t, 120)}" for code, t in existing[:max_items]]
    return "\n".join(lines) or "(없음)"


def extract(db: Session, m: Meeting, chat=None) -> dict:
    from app.ai import registry  # noqa: PLC0415

    segs = _segments(db, m)
    if not segs:
        raise SIError("전사 기록이 없는 회의입니다.", 409)
    lines, total, cut = [], 0, False
    for s in segs:
        line = f"[{hms(float(s.get('start', 0)))}] {sanitize(s.get('text', ''), 400)}"
        if total + len(line) > MAX_CHARS:
            cut = True
            break
        lines.append(line)
        total += len(line)
    model, _ = settings_service.llm_model(db)
    existing = [(r.req_code, r.title) for r in db.scalars(select(Requirement).where(Requirement.project_id == m.project_id, Requirement.deleted_at.is_(None)))]
    call = chat or registry.llm().chat_json
    result, _ = call(system=prompt_service.render(PROMPT), user="<earlier>\n" + _earlier(db, m, existing) + "\n</earlier>\n<transcript>\n" + "\n".join(lines)
                     + "\n</transcript>\n\n이번 회의의 요구사항·변경 요청 후보를 찾으세요.", schema=_Answer, model=model, purpose="meeting_candidates")
    pending = {(a.kind, (a.proposed or {}).get("title")) for a in db.scalars(select(ApprovalRequest).where(
        ApprovalRequest.target_type == "meeting", ApprovalRequest.target_id == m.id, ApprovalRequest.kind.in_((REQ_KIND, CR_KIND))))}
    made, dropped = {"requirements": 0, "change_requests": 0}, []
    tasks = [a.task for a in db.scalars(select(ActionItem).where(ActionItem.meeting_id == m.id))]
    cr_segments = set()
    for it in result.change_requests[:MAX_EACH]:  # where a change was found, the same sentence is not also a new requirement
        seg = find_segment(it.quote, segs)
        if seg is not None and (it.before or "").strip().lower() not in _NO_BEFORE:
            cr_segments.add(float(seg.get("start", 0)))
    for kind, items in ((CR_KIND, result.change_requests[:MAX_EACH]), (REQ_KIND, result.requirements[:MAX_EACH])):
        for it in items:
            title = sanitize(it.title, 120)
            if not title:
                dropped.append("제목 없음")
                continue
            seg = find_segment(it.quote, segs)
            if seg is None:
                dropped.append(f"'{title}': 근거 발언이 기록에 없음")
                continue
            why = _not_a_candidate(kind, it, title, tasks, cr_segments, float(seg.get("start", 0)))
            if why:
                dropped.append(f"'{title}': {why}")
                continue
            if (kind, title) in pending:
                continue  # proposed before (decided or not): not again
            ref = {"meeting_id": m.id, "timestamp": hms(float(seg.get("start", 0))), "quote": sanitize(seg.get("text", ""), 400)}
            if kind == REQ_KIND:
                proposed: dict[str, Any] = {"title": title, "description": sanitize(it.description, 800),
                                            "category": it.category if it.category in ("FUNCTIONAL", "NON_FUNCTIONAL", "INTERFACE", "DATA", "SECURITY", "PERFORMANCE", "OTHER") else "OTHER",
                                            "priority": it.priority if it.priority in ("HIGH", "MEDIUM", "LOW") else "MEDIUM", "source_ref": ref}
                like = similar(title, existing)
            else:
                proposed = {"title": title, "cr_type": it.cr_type if it.cr_type in ("SCOPE_ADD", "SCOPE_CHANGE", "SCOPE_REMOVE", "SCHEDULE", "TECHNICAL", "OTHER") else "OTHER",
                            "reason": sanitize(it.reason, 800), "before_text": sanitize(it.before, 400) or None, "after_text": sanitize(it.after, 400) or None,
                            "source_ref": ref}
                like = None
            _create_request(db, m, kind, proposed, {"quote": ref["quote"], "timestamp": ref["timestamp"], "similar_to": like, "model": model,
                                                    "prompt_version": prompt_service.PROMPT_VERSIONS[PROMPT]})
            pending.add((kind, title))
            made["requirements" if kind == REQ_KIND else "change_requests"] += 1
    return made | {"dropped": dropped, "truncated": cut}


def _not_a_candidate(kind: str, it: Any, title: str, tasks: list[str], cr_segments: set[float], seg_start: float) -> str | None:
    """Rule checks after the model: why this answer is not kept (None = keep)."""
    if kind == CR_KIND:
        if (it.before or "").strip().lower() in _NO_BEFORE:
            return "이전 내용이 없어 변경이 아님(처음 정한 것)"
        return None
    text = f"{title} {it.description}"
    if any(similar(title, [("업무", t)]) or similar(t, [("업무", title)]) for t in tasks):
        return "이번 회의의 업무(할 일)와 같음"
    if _DATE.search(text) or (_SCHEDULE_WORDS.search(title) and not re.search(r"기능|화면|조회|출력|연동|보안|성능", title)):
        return "일정·기한·담당 결정으로 보여 요구사항이 아님"
    if seg_start in cr_segments:
        return "같은 발언이 변경 요청 후보로 잡힘"
    return None


def _create_request(db: Session, m: Meeting, kind: str, proposed: dict, evidence: dict) -> ApprovalRequest:
    from app.core import approvals  # noqa: PLC0415

    label = "요구사항" if kind == REQ_KIND else "변경 요청"
    return approvals.create(db, kind, title=f"[{label} 후보] {proposed['title']}", proposed=proposed, project_id=m.project_id, target_type="meeting",
                            target_id=m.id, evidence=evidence, requested_by="ai")


# ---- approval handlers ----------------------------------------------------------------------------------


def _merged(req: ApprovalRequest, edits: dict | None, allowed: tuple[str, ...]) -> dict:
    from app.core.approvals import ApprovalError  # noqa: PLC0415

    edits = edits or {}
    bad = set(edits) - set(allowed)
    if bad:
        raise ApprovalError(f"고칠 수 없는 항목입니다: {', '.join(sorted(bad))}", 422)
    return {k: v for k, v in ({**req.proposed, **edits}).items() if k in allowed}


def _apply_req(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415
    from app.services.si import requirement, trace  # noqa: PLC0415

    m = db.get(Meeting, req.target_id)
    if m is None or m.project_id != req.project_id:
        raise ApprovalError("회의가 지워졌거나 다른 프로젝트로 옮겨져 등록할 수 없습니다.", 409)
    values = _merged(req, edits, REQ_FIELDS)
    try:
        r = requirement.create(db, req.project_id, values | {"source": "MEETING", "source_ref": req.proposed.get("source_ref")}, by=req.decided_by or "unknown",
                               commit=False)
    except SIError as exc:
        raise ApprovalError(str(exc), exc.status_code) from exc
    trace.add_confirmed(db, req.project_id, source=("REQUIREMENT", r.id), relation="DERIVED_FROM", target=("MEETING", m.id), by=req.decided_by or "unknown",
                        note="회의 후보 승인으로 등록")
    req.proposed = {**req.proposed, "created_id": r.id, "created_code": r.req_code, "created_title": r.title}


def _apply_cr(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415
    from app.services.si import change, trace  # noqa: PLC0415

    m = db.get(Meeting, req.target_id)
    if m is None or m.project_id != req.project_id:
        raise ApprovalError("회의가 지워졌거나 다른 프로젝트로 옮겨져 등록할 수 없습니다.", 409)
    values = _merged(req, edits, CR_FIELDS)
    try:
        c = change.create(db, req.project_id, values | {"requester_name": f"회의: {m.title}", "requested_at": m.meeting_date}, targets=[],
                          by=req.decided_by or "unknown", user_id=None, commit=False, source="MEETING", source_ref=req.proposed.get("source_ref"))
    except SIError as exc:
        raise ApprovalError(str(exc), exc.status_code) from exc
    trace.add_confirmed(db, req.project_id, source=("CHANGE_REQUEST", c.id), relation="DISCUSSED_IN", target=("MEETING", m.id), by=req.decided_by or "unknown",
                        note="회의 후보 승인으로 등록")
    req.proposed = {**req.proposed, "created_id": c.id, "created_code": c.cr_code, "created_title": c.title}


def register_approvals() -> None:
    from app.core import approvals  # noqa: PLC0415

    approvals.register(REQ_KIND, approvals.Handler(apply=_apply_req, permission="req.edit"))
    approvals.register(CR_KIND, approvals.Handler(apply=_apply_cr, permission="cr.edit"))


# ---- job ------------------------------------------------------------------------------------------------


def candidates_of(db: Session, m: Meeting) -> list[ApprovalRequest]:
    return list(db.scalars(select(ApprovalRequest).where(ApprovalRequest.target_type == "meeting", ApprovalRequest.target_id == m.id,
                                                         ApprovalRequest.kind.in_((REQ_KIND, CR_KIND))).order_by(ApprovalRequest.created_at)))


def latest_job(db: Session, m: Meeting) -> BackgroundJob | None:
    return db.scalar(select(BackgroundJob).where(BackgroundJob.kind == JOB_KIND, BackgroundJob.target_id == m.id).order_by(BackgroundJob.created_at.desc()).limit(1))


def enqueue(db: Session, m: Meeting, by: str) -> BackgroundJob:
    if not m.project_id:
        raise SIError("프로젝트에 연결된 회의만 후보를 찾을 수 있습니다.", 409)
    if not _segments(db, m):
        raise SIError("전사 기록이 없는 회의입니다. 회의 처리가 끝난 뒤 다시 시도하세요.", 409)
    try:
        return background_jobs.enqueue(db, JOB_KIND, payload={"meeting_id": m.id}, project_id=m.project_id, target_type="meeting", target_id=m.id,
                                       dedupe_key=f"{JOB_KIND}:{m.id}", created_by=by)
    except background_jobs.DuplicateJobError as exc:
        raise SIError(str(exc), 409) from exc


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    mid = (ctx.job.payload or {}).get("meeting_id")
    m = ctx.db.get(Meeting, mid) if mid else None
    if m is None or not m.project_id:
        raise background_jobs.JobFailed("프로젝트에 연결된 회의를 찾을 수 없습니다.")
    ctx.progress(20, "AI가 요구사항·변경 요청 후보를 찾는 중")
    try:
        out = extract(ctx.db, m)
    except SIError as exc:
        raise background_jobs.JobFailed(str(exc)) from exc
    except llm_service.LLMError as exc:
        raise background_jobs.JobFailed(f"후보를 찾지 못했습니다: {exc}") from exc
    return out


background_jobs.register(JOB_KIND, run_job)
register_approvals()


def out(a: ApprovalRequest) -> dict:
    p = a.proposed or {}
    return {"id": a.id, "kind": a.kind, "kind_label": "요구사항" if a.kind == REQ_KIND else "변경 요청", "status": a.status, "proposed": p,
            "evidence": a.evidence, "created_at": a.created_at.isoformat(), "decided_by": a.decided_by,
            "decided_at": a.decided_at.isoformat() if a.decided_at else None, "decision_note": a.decision_note,
            "created": {"id": p.get("created_id"), "code": p.get("created_code"), "title": p.get("created_title")} if p.get("created_id") else None}

