"""AI draft of a report → a new version. The AI writes section text only; tables come from the DB.

Runs as the `report_generate` background job (one heavy AI task at a time, meeting analyses first).
If the LLM is unavailable the draft is still produced from the records (origin RECORDS) with a note.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.project_memory_agent import sanitize
from app.ai import registry
from app.models import Report, utcnow
from app.services import background_jobs, llm_service, prompt_service, settings_service
from app.services.chat import verify
from app.services.chat.retrieval import Source
from app.services.report import ReportError, data as rdata

log = logging.getLogger(__name__)
JOB_KIND = "report_generate"
RECORD_CHARS = 12000
NO_AI_TEXT = "- (AI 초안 없음 — 아래 표와 근거 자료를 참고해 작성하세요.)"


class SectionText(BaseModel):
    key: str = Field(description="섹션 key (지정된 값만)")
    body: str = Field(description="개조식 본문. 줄마다 '- '로 시작하고 근거 [S#]")


class ReportDraft(BaseModel):
    sections: list[SectionText]


# Which records a section is about (used for the draft without the LLM).
_SECTION_KINDS = {
    "summary": ("MEETING", "PROJECT", "MEETING_RECORD"), "overview": ("PROJECT", "MEETING"), "progress": ("MEETING",),
    "discussion": ("MEETING_RECORD",), "background": ("MEETING_RECORD", "DOCUMENT"), "content": ("DOCUMENT", "MEETING_RECORD"),
    "decisions": ("DECISION",), "result": ("DECISION",), "issues": ("ISSUE",), "details": ("ISSUE",), "response": ("ISSUE", "DECISION"),
    "next": ("ISSUE",), "open": ("ISSUE",), "remaining": ("ISSUE",),
    # SI-J kinds
    "cr_summary": ("CHANGE_REQUEST",), "cr_details": ("CHANGE_REQUEST",), "cr_impact": ("CHANGE_REQUEST",), "cr_next": ("CHANGE_REQUEST",),
    "test_summary": ("TEST",), "test_result": ("TEST",), "test_defects": ("DEFECT",), "test_risk": ("TEST",), "test_next": ("DEFECT", "TEST"),
    "dl_summary": ("DELIVERABLE",), "dl_status": ("DELIVERABLE",), "dl_gaps": ("DELIVERABLE",), "dl_next": ("DELIVERABLE",),
    "cp_overview": ("PROJECT",), "cp_scope": ("REQUIREMENT",), "cp_schedule": ("WBS",), "cp_deliverables": ("DELIVERABLE",),
    "cp_quality": ("TEST", "DEFECT"), "cp_changes": ("CHANGE_REQUEST",), "cp_open": ("ISSUE", "DEFECT"),
    # PHASE 8 personal reports: each section only from its own kind of record
    "p_done": ("ACHIEVEMENT",), "p_progress": ("ONGOING",), "p_plan": ("PLAN",), "p_issues": ("ISSUE",),
}
CUSTOM_RECORDS_TEXT = "- (추가 섹션은 기록 목록으로 채우지 않습니다 — 직접 작성하세요.)"


def _records_body(key: str, sources: list[Source]) -> str:
    if key.startswith("custom_"):
        return CUSTOM_RECORDS_TEXT

    def pick(s: Source) -> bool:
        if key == "done":
            return s.kind == "TASK" and "완료" in s.text
        if key in ("plan", "ongoing", "tasks", "actions"):
            return s.kind == "TASK" and "상태 완료" not in s.text
        if key == "delayed":
            return s.kind == "TASK" and ("지연" in s.text or "보류" in s.text)
        return s.kind in _SECTION_KINDS.get(key, ())

    lines = [f"- [{s.project_name}] {s.title}: {s.text} [{s.ref}]" for s in sources if pick(s)][:8]
    return "\n".join(lines) or "- 해당 기간 기록 없음"


def _block(sources: list[Source]) -> str:
    lines, used = [], 0
    for s in sources:
        line = f"[{s.ref}] (프로젝트: {sanitize(s.project_name, 80)}) {sanitize(s.title, 140)}" + (f" | {s.date}" if s.date else "") + f" | {sanitize(s.text, 460)}"
        if used + len(line) > RECORD_CHARS:
            break
        lines.append(line)
        used += len(line)
    return "<work_records>\n" + "\n".join(lines) + "\n</work_records>"


def draft(db: Session, r: Report, *, today: date | None = None, chat: Callable[..., tuple] | None = None) -> dict:
    """Returns {content, sources, notes, origin, llm_model} for a new version (does not save)."""
    from app.services.report import templates  # noqa: PLC0415

    secs = templates.sections_for(db, r)  # SI-J: the template's sections, else the kind's (unchanged default)
    d = rdata.gather(db, r, today)
    tables = [t.as_dict() for t in d.tables]
    notes: list[str] = []
    if not d.sources:
        sections = [{"key": s["key"], "title": s["title"], "body": "- 해당 기간 기록 없음"} for s in secs]
        notes.append("선택한 범위와 기간에 보고서에 쓸 기록이 없습니다.")
        return {"content": {"sections": sections, "tables": tables, "facts": d.facts}, "sources": [], "notes": notes, "origin": "RECORDS", "llm_model": None}

    model, _ = settings_service.llm_model(db)
    user = ("\n".join(d.facts) + "\n\n작성할 섹션 (key: 제목):\n"
            + "\n".join(f"- {s['key']}: {s['title']}" + (f" (작성 지침: {sanitize(s['guide'], 300)})" if s.get("guide") else "") for s in secs)
            + "\n\n" + _block(d.sources) + "\n\n위 섹션을 모두, 지정된 key로 작성하세요.")
    call = chat or registry.llm().chat_json
    origin, used_model = "AI", model
    try:
        result, _ = call(system=prompt_service.render("report_system"), user=user, schema=ReportDraft, model=model, purpose="report")
        by_key = {s.key.strip(): s.body for s in result.sections}
    except llm_service.LLMError as exc:
        log.warning("Report LLM failed: %s", exc)
        notes.append(f"AI 초안을 만들지 못해 기록 목록으로 초안을 만들었습니다({exc}). ‘다시 생성’으로 AI 초안을 다시 만들 수 있습니다.")
        by_key, origin, used_model = {}, "RECORDS", None

    refs = {s.ref for s in d.sources}
    achievements = {s.ref for s in d.sources if s.kind == "ACHIEVEMENT"}
    texts = {s.ref: f"{s.text} {s.date or ''}" for s in d.sources} | {"_facts": " ".join(d.facts)}  # the report period is a known date
    sections, cited = [], set()
    for sec in secs:
        key, title = sec["key"], sec["title"]
        if origin == "RECORDS":
            body = _records_body(key, d.sources)
        elif key not in by_key or not by_key[key].strip():
            body = NO_AI_TEXT
            notes.append(f"‘{title}’ 섹션을 AI가 쓰지 않았습니다.")
        else:
            c = verify.check(by_key[key], refs, texts)
            body = achievements_only(c.text, achievements) if key == "p_done" else c.text
            cited |= set(c.used)
            notes += [f"[{title}] {n}" for n in c.notes]
        sections.append({"key": key, "title": title, "body": body})
    if origin == "RECORDS":
        cited = {s.ref for s in d.sources}
    src = [s.as_dict() | {"cited": s.ref in cited} for s in d.sources]
    return {"content": {"sections": sections, "tables": tables, "facts": d.facts}, "sources": src, "notes": notes, "origin": origin, "llm_model": used_model}


def achievements_only(body: str, achievements: set[str]) -> str:
    """PHASE 8: a line of the '실적' section must cite at least one [실적] record; otherwise it is marked as unbacked
    (a plan or an item in progress is not an achievement)."""
    out = []
    for line in body.split("\n"):
        refs = set(verify.REF.findall(line))
        if line.strip() and not any(f"S{n}" in achievements for n in refs) and verify.UNBACKED.strip() not in line:
            line = line.rstrip() + verify.UNBACKED
        out.append(line)
    return "\n".join(out)


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    from app.services.report import service  # noqa: PLC0415

    rid = (ctx.job.payload or {}).get("report_id")
    r = ctx.db.get(Report, rid) if rid else None
    if r is None:
        raise background_jobs.JobFailed("보고서를 찾을 수 없습니다(삭제되었을 수 있습니다).")
    ctx.progress(10, "기록을 모으는 중")
    try:
        out = draft(ctx.db, r)
    except ReportError as exc:
        r.generation, r.generation_message, r.updated_at = "FAILED", str(exc), utcnow()
        ctx.db.commit()
        return {"status": "FAILED", "message": str(exc)}
    except Exception as exc:
        ctx.db.rollback()
        r = ctx.db.get(Report, rid)
        r.generation, r.generation_message = "FAILED", f"초안을 만드는 중 오류가 발생했습니다 ({type(exc).__name__}). 다시 생성해 보세요."
        ctx.db.commit()
        raise
    v = service.add_version(ctx.db, r, out["content"], out["sources"], out["notes"], out["origin"], "ai", note=None, llm_model=out["llm_model"])
    r.generation, r.generation_message = "READY", None
    ctx.db.commit()
    return {"status": "READY", "version": v.version, "origin": out["origin"]}


background_jobs.register(JOB_KIND, run_job)
