"""SI-H: LLM change-impact suggestions for a change request (MODULE 05/10 'Change Impact Agent').

The local model picks, from a bounded list of the project's own objects, the ones a change may affect,
each with a kind, a one-sentence reason and a confidence. Every answer is checked before it is kept:
only listed candidates, a valid kind, a non-empty reason without predictive wording. Kept answers are
stored as PROPOSED impacts (origin AI) — a PM/PL confirms or dismisses each one, exactly like the rule-based
proposals. Nothing is confirmed, approved or changed by the model.
"""

from __future__ import annotations

import logging
import re
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.project_memory_agent import sanitize
from app.models import ChangeImpact, ChangeRequest, Deliverable, ProjectDecision, Requirement, TestCase, WbsItem, utcnow
from app.services import background_jobs, llm_service, prompt_service, settings_service
from app.services.si import SIError
from app.services.si import history as hist

log = logging.getLogger(__name__)
JOB_KIND = "change_impact_ai"
PROMPT = "change_impact"
MAX_CANDIDATES = 40
MAX_IMPACTS = 10
MAX_CONFIDENCE = 0.9  # an AI suggestion is never shown as certain
FORBIDDEN = re.compile(r"것이다|것입니다|겠|예상|전망|예측|확실|틀림없|분명|반드시|불가피")
_WORD = re.compile(r"[가-힣A-Za-z0-9]{2,}")


class _Impact(BaseModel):
    ref: str = Field(description="후보 번호 예: C3")
    kind: Literal["MODIFY", "ADD", "REMOVE", "RETEST", "RESCHEDULE", "REVIEW"] = "REVIEW"
    reason: str = Field(default="", max_length=400)
    confidence: float = Field(default=0.5, ge=0, le=1)


class _Answer(BaseModel):
    impacts: list[_Impact] = Field(default_factory=list, max_length=20)


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text or "")}


def candidates(db: Session, c: ChangeRequest) -> list[dict]:
    """The project's objects not already listed on this change request, best word overlap first (at most MAX_CANDIDATES)."""
    have = {(i.target_type, i.target_id) for i in db.scalars(select(ChangeImpact).where(ChangeImpact.change_request_id == c.id))}
    pid = c.project_id
    pool: list[dict] = []
    for r in db.scalars(select(Requirement).where(Requirement.project_id == pid, Requirement.deleted_at.is_(None), Requirement.status != "REJECTED")):
        pool.append({"type": "REQUIREMENT", "id": r.id, "text": f"요구사항 {r.req_code} {r.title} — {(r.description or '')[:160]}"})
    children = {p for (p,) in db.execute(select(WbsItem.parent_id).where(WbsItem.project_id == pid, WbsItem.deleted_at.is_(None), WbsItem.parent_id.is_not(None)))}
    for w in db.scalars(select(WbsItem).where(WbsItem.project_id == pid, WbsItem.deleted_at.is_(None), WbsItem.status != "CANCELLED")):
        if w.id not in children:
            when = f" ({w.planned_start}~{w.planned_end})" if w.planned_start and w.planned_end else ""
            pool.append({"type": "WBS", "id": w.id, "text": f"WBS 작업 {w.title}{when}"})
    for d in db.scalars(select(Deliverable).where(Deliverable.project_id == pid, Deliverable.deleted_at.is_(None))):
        pool.append({"type": "DELIVERABLE", "id": d.id, "text": f"산출물 {d.title}"})
    for t in db.scalars(select(TestCase).where(TestCase.project_id == pid, TestCase.deleted_at.is_(None), TestCase.status == "ACTIVE")):
        pool.append({"type": "TEST_CASE", "id": t.id, "text": f"테스트 케이스 {t.tc_code} {t.title}"})
    for d in db.scalars(select(ProjectDecision).where(ProjectDecision.project_id == pid)):
        pool.append({"type": "DECISION", "id": d.id, "text": f"결정사항 {d.decision_content[:160]}"})
    pool = [p for p in pool if (p["type"], p["id"]) not in have]
    q = _words(f"{c.title} {c.reason} {c.description} {c.before_text or ''} {c.after_text or ''}")
    pool.sort(key=lambda p: -len(q & _words(p["text"])))
    out = pool[:MAX_CANDIDATES]
    for n, p in enumerate(out, 1):
        p["ref"] = f"C{n}"
    return out


def check(answer: _Answer, cands: list[dict]) -> tuple[list[dict], list[str]]:
    """(kept impacts, reasons for dropped ones)."""
    by_ref = {c["ref"]: c for c in cands}
    kept, dropped, seen = [], [], set()
    for i in answer.impacts:
        ref = i.ref.strip().strip("[]")
        if ref not in by_ref:
            dropped.append(f"{ref}: 후보에 없는 번호")
            continue
        if ref in seen:
            continue
        reason = sanitize(i.reason or "", 200)
        if not reason:
            dropped.append(f"{ref}: 이유 없음")
            continue
        if m := FORBIDDEN.search(reason):
            dropped.append(f"{ref}: 단정·예측 표현('{m.group(0)}')")
            continue
        seen.add(ref)
        kept.append(by_ref[ref] | {"kind": i.kind, "reason": reason, "confidence": round(min(max(i.confidence, 0.0), MAX_CONFIDENCE), 2)})
        if len(kept) >= MAX_IMPACTS:
            break
    return kept, dropped


def suggest(db: Session, c: ChangeRequest, chat=None) -> dict:
    from app.ai import registry  # noqa: PLC0415

    cands = candidates(db, c)
    if not cands:
        return {"added": 0, "dropped": [], "candidates": 0}
    model, _ = settings_service.llm_model(db)
    cr = sanitize(f"[{c.cr_code}] {c.title} | 유형 {c.cr_type} | 사유: {c.reason} | 내용: {c.description} | 변경 전: {c.before_text or '-'} | 변경 후: {c.after_text or '-'}", 2000)
    block = "<change_request>\n" + cr + "\n</change_request>\n<candidates>\n" + "\n".join(f"[{p['ref']}] {sanitize(p['text'], 240)}" for p in cands) + "\n</candidates>"
    call = chat or registry.llm().chat_json
    result, _ = call(system=prompt_service.render(PROMPT), user=f"{block}\n\n이 변경 때문에 함께 검토해야 할 수 있는 후보를 고르세요.", schema=_Answer, model=model,
                     purpose="change_impact")
    kept, dropped = check(result, cands)
    now = utcnow()
    for k in kept:
        if db.scalar(select(ChangeImpact.id).where(ChangeImpact.change_request_id == c.id, ChangeImpact.target_type == k["type"], ChangeImpact.target_id == k["id"])):
            continue  # added meanwhile (by a user or the rule analysis): theirs stays
        db.add(ChangeImpact(change_request_id=c.id, target_type=k["type"], target_id=k["id"], impact_kind=k["kind"], description="", origin="AI", depth=0,
                            confidence=k["confidence"], status="PROPOSED", created_at=now,
                            evidence={"reason": k["reason"], "model": model, "prompt_version": prompt_service.PROMPT_VERSIONS[PROMPT]}))
    hist.record(db, project_id=c.project_id, target_type="CHANGE_REQUEST", target_id=c.id, field="analysis", old=None,
                new=f"AI 제안 {len(kept)}건 추가" + (f" · 검증에서 뺀 답 {len(dropped)}건" if dropped else ""), by="ai", source="SYSTEM")
    db.commit()
    return {"added": len(kept), "dropped": dropped, "candidates": len(cands)}


def latest_job(db: Session, c: ChangeRequest) -> background_jobs.BackgroundJob | None:
    from app.models import BackgroundJob  # noqa: PLC0415

    return db.scalar(select(BackgroundJob).where(BackgroundJob.kind == JOB_KIND, BackgroundJob.target_id == c.id).order_by(BackgroundJob.created_at.desc()).limit(1))


def enqueue(db: Session, c: ChangeRequest, by: str):
    if c.status not in ("SUBMITTED", "REVIEW"):
        raise SIError("제출·검토 상태에서 AI 영향 분석을 할 수 있습니다.", 409)
    try:
        return background_jobs.enqueue(db, JOB_KIND, payload={"change_request_id": c.id}, project_id=c.project_id, target_type="change_request",
                                       target_id=c.id, dedupe_key=f"{JOB_KIND}:{c.id}", created_by=by)
    except background_jobs.DuplicateJobError as exc:
        raise SIError(str(exc), 409) from exc


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    cid = (ctx.job.payload or {}).get("change_request_id")
    c = ctx.db.get(ChangeRequest, cid) if cid else None
    if c is None or c.deleted_at is not None:
        raise background_jobs.JobFailed("변경 요청을 찾을 수 없습니다.")
    if c.status not in ("SUBMITTED", "REVIEW"):
        raise background_jobs.JobFailed("변경 요청이 제출·검토 상태가 아니어서 분석하지 않았습니다.")
    ctx.progress(20, "AI가 영향 후보를 고르는 중")
    try:
        return suggest(ctx.db, c)
    except llm_service.LLMError as exc:
        raise background_jobs.JobFailed(f"AI 영향 분석을 하지 못했습니다: {exc}") from exc


background_jobs.register(JOB_KIND, run_job)
