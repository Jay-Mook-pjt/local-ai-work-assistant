"""AI Meeting Briefing (PI-2).

Sections built from the project snapshot (PI-1, cached) — exact, every item with its sources:
    recent_meetings · last_decisions · open_tasks · overdue_tasks · open_issues · schedule_changes ·
    related_documents · record_questions (from the last meeting's "next checks", overdue tasks,
    unconfirmed continuity findings)
AI part (worker job `briefing_generate`, local LLM): questions to ask and suggested agenda items, each
citing [S#] records; items without a valid citation, or with dates not found in the cited records,
are dropped. With no records at all, the AI is not called.

Only records from BEFORE the scheduled date are used ("overdue" is judged on that date), and the
meeting being prepared is never its own source. Same inputs + same project data → the existing
briefing is reused instead of calling the AI again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.project_memory_agent import sanitize
from app.intelligence import engine
from app.intelligence.fingerprint import project_fingerprint
from app.models import KnowledgeDocument, MeetingBriefing, Project, utcnow
from app.services import background_jobs, history_search as hs, llm_service, prompt_service, settings_service
from app.services.chat import verify

log = logging.getLogger(__name__)
JOB_KIND = "briefing_generate"
LIMITS = {"recent_meetings": 3, "last_decisions": 8, "open_tasks": 10, "overdue_tasks": 10, "open_issues": 8, "schedule_changes": 8,
          "related_documents": 5, "record_questions": 8}
TITLES = {
    "recent_meetings": "최근 회의 요약", "last_decisions": "지난 회의 결정사항", "open_tasks": "미완료 업무", "overdue_tasks": "지연 업무",
    "open_issues": "해결되지 않은 이슈", "schedule_changes": "일정 변경 이력", "related_documents": "관련 문서", "record_questions": "기록에서 나온 확인 사항",
}
STATUS_KO = {"TODO": "대기", "IN_PROGRESS": "진행 중", "BLOCKED": "보류", "COMPLETED": "완료", "CANCELLED": "취소"}
FIELD_KO = {"due_date": "마감일", "start_date": "시작일", "status": "상태"}


class BriefingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


# ---- relevance to the agenda -------------------------------------------------------------------


def _query(db: Session, agenda: list[str]) -> hs.Query:
    return hs.build_query(db, title=" ".join(agenda))


def _matched(text: str, q: hs.Query) -> list[str]:
    feats = hs._feats(text or "")  # noqa: SLF001 - same tokenisation as the meeting search
    out = []
    for w in q.terms:
        fs = hs.features(w)
        if fs and sum(1 for f in fs if f in feats) / len(fs) >= hs.WORD_MATCH:
            out.append(q.show(w))
    return out


# ---- sections ----------------------------------------------------------------------------------------


class _Sources:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self._index: dict[str, str] = {}

    def add(self, key: str, kind: str, title: str, text: str, date_: str | None, link: dict) -> str:
        if key in self._index:
            return self._index[key]
        ref = f"S{len(self.items) + 1}"
        self._index[key] = ref
        self.items.append({"ref": ref, "kind": kind, "title": title, "text": sanitize(text, 400), "date": date_, "link": link})
        return ref


def build_sections(db: Session, b: MeetingBriefing) -> tuple[dict, list[dict], str]:
    """(sections, sources, fingerprint). Deterministic: no AI."""
    sched = b.scheduled_date or date.today()
    snap, _ = engine.snapshot(db, b.project_id, today=sched)
    fp = project_fingerprint(db, b.project_id, sched)
    q = _query(db, b.agenda or [])
    src = _Sources()
    before = [m for m in snap["meetings"] if m["date"] < sched.isoformat() and m["id"] != b.meeting_id]
    before_ids = {m["id"] for m in before}
    by_id = {m["id"]: m for m in snap["meetings"]}
    sections: dict[str, list[dict]] = {k: [] for k in TITLES}

    def meeting_link(mid: str | None, ts: str | None = None) -> dict:
        if not mid:
            return {}
        return {"type": "meeting", "meeting_id": mid} | ({"ts": ts} if ts and re.fullmatch(r"\d{2}:\d{2}:\d{2}", ts or "") else {})

    def mtitle(mid: str | None) -> str:
        m = by_id.get(mid or "")
        return f"{m['date']} {m['title']}" if m else "(회의)"

    for m in list(reversed(before))[: LIMITS["recent_meetings"]]:
        ref = src.add(f"m:{m['id']}", "MEETING", f"회의: {m['title']}", m["summary"] or "(회의록 없음)", m["date"], meeting_link(m["id"]))
        sections["recent_meetings"].append({"text": f"{m['date']} {m['title']} — {m['summary'] or '회의록 없음'}", "refs": [ref]})

    last = before[-1]["id"] if before else None
    decisions = [d for d in snap["decisions"] if d["meeting_id"] in before_ids and d["status"] in ("ACTIVE", "RECORDED")]
    decisions.sort(key=lambda d: (d["meeting_id"] != last, -len(_matched(d["content"], q)), -int((d["meeting_date"] or "0").replace("-", ""))))
    for d in decisions[: LIMITS["last_decisions"]]:
        ref = src.add(f"d:{d['id']}", "DECISION", f"결정 — {mtitle(d['meeting_id'])}", d["content"], d["meeting_date"], meeting_link(d["meeting_id"], d["timestamp"]))
        tag = "확정 기록" if d["kind"] == "CONFIRMED" else ("지난 회의" if d["meeting_id"] == last else "회의록")
        sections["last_decisions"].append({"text": d["content"], "refs": [ref], "tag": tag, "matched": _matched(d["content"], q)})

    tasks = [t for t in snap["tasks"] if t["meeting_id"] in before_ids and not t["closed"]]
    overdue = [t for t in tasks if t["status"] == "DELAYED" or (t["due_date"] and t["due_date"] < sched.isoformat())]
    over_ids = {t["id"] for t in overdue}

    def task_item(t: dict) -> dict:
        due = t["due_date"] or (t["deadline"] if t["deadline"] and t["deadline"] != "미확인" else "미정")
        mentions = t.get("mentions") or []
        repeated = sum(1 for x in mentions if x["kind"] in ("CONTINUED", "DELAYED", "NEEDS_CONFIRMATION"))
        text = f"{t['task']} — 담당 {t['assignee']} · {STATUS_KO.get(t['display_status'], t['display_status'])} · 기한 {due}"
        ref = src.add(f"t:{t['id']}", "TASK", f"업무 — {mtitle(t['meeting_id'])}", f"{text} · 근거: {t['evidence'] or '-'}", t["meeting_date"],
                      {"type": "task", "task_id": t["id"], "meeting_id": t["meeting_id"]} | ({"ts": t["timestamp"]} if t["timestamp"] else {}))
        return {"text": text, "refs": [ref], "matched": _matched(t["task"], q), "repeated": repeated}

    rank = lambda t: (-len(_matched(t["task"], q)), t["due_date"] or "9999", t["meeting_date"])  # noqa: E731
    sections["overdue_tasks"] = [task_item(t) for t in sorted(overdue, key=rank)[: LIMITS["overdue_tasks"]]]
    sections["open_tasks"] = [task_item(t) for t in sorted((t for t in tasks if t["id"] not in over_ids), key=rank)[: LIMITS["open_tasks"]]]

    issues = [i for i in snap["issues"] if i["kind"] != "NEXT_CHECK" and i["status"] not in ("RESOLVED", "CLOSED")
              and (i["kind"] == "CONFIRMED" or i["meeting_id"] in before_ids)]
    issues.sort(key=lambda i: (i["kind"] != "CONFIRMED", -len(_matched(i["content"], q)), -int((i["meeting_date"] or "0").replace("-", ""))))
    for i in issues[: LIMITS["open_issues"]]:
        ref = src.add(f"i:{i['id']}", "ISSUE", f"이슈 — {mtitle(i['meeting_id'])}" if i["meeting_id"] else "확정 이슈", i["content"], i["meeting_date"],
                      meeting_link(i["meeting_id"]))
        sections["open_issues"].append({"text": i["content"] + (f" (심각도 {i['severity']})" if i.get("severity") else ""), "refs": [ref],
                                        "matched": _matched(i["content"], q)})

    task_names = {t["id"]: t for t in snap["tasks"]}
    changes = [c for c in snap["changes"] if c["field"] in ("due_date", "start_date") and c["at"][:10] < sched.isoformat()]
    for c in sorted(changes, key=lambda c: c["at"], reverse=True)[: LIMITS["schedule_changes"]]:
        t = task_names.get(c["task_id"])
        if t is None:
            continue
        text = f"{t['task']}: {FIELD_KO.get(c['field'], c['field'])} {c['old'] or '(없음)'} → {c['new'] or '(없음)'} ({c['at'][:10]}, {c['by']})"
        ref = src.add(f"c:{c['task_id']}:{c['at']}", "CHANGE", "일정 변경 이력", text + (f" 근거: {c['evidence']}" if c["evidence"] else ""), c["at"][:10],
                      {"type": "task", "task_id": t["id"], "meeting_id": t["meeting_id"]})
        sections["schedule_changes"].append({"text": text, "refs": [ref]})
    sched_f = lambda f: f["aspect"] == "SCHEDULE" and f["target_type"] == "TASK" and f["type"] in ("CHANGED", "NEEDS_CONFIRMATION")  # noqa: E731 - PI-9
    for f in [f for f in snap["findings"] if f["meeting_id"] in before_ids and (f["type"] == "DELAYED" or (f["type"] == "CHANGED" and f["target_type"] == "DECISION")
                                                                                 or sched_f(f))]:
        if len(sections["schedule_changes"]) >= LIMITS["schedule_changes"]:
            break
        label = ("기한 변경" if f["type"] == "CHANGED" else "기한 확인 필요") if sched_f(f) else "지연" if f["type"] == "DELAYED" else "결정 변경"
        from app.intelligence.overview import _tidy  # noqa: PLC0415

        text = f"[{label}] {f['subject']}" + (f": {_tidy(f['before'])} → {_tidy(f['after'])}" if f["before"] or f["after"] else "")
        ref = src.add(f"f:{f['id']}", "FINDING", f"연속성 분석 — {mtitle(f['meeting_id'])}", text + (f" 근거: {f['evidence']}" if f["evidence"] else ""),
                      by_id.get(f["meeting_id"], {}).get("date"), meeting_link(f["meeting_id"], f["timestamp"]))
        sections["schedule_changes"].append({"text": text, "refs": [ref]})

    # documents: chosen ones first (best passage for the agenda), then the best agenda matches
    from app.services.knowledge import search as ks  # noqa: PLC0415

    chosen = list(b.document_ids or [])
    picked: list[tuple[str, object, object, str]] = []
    if b.agenda and q.terms:
        hits, _ = ks.search_documents(db, b.project_id, q, document_ids=chosen or None, limit=10)
        seen = set()
        for h in hits:
            if h.document.id not in seen:
                seen.add(h.document.id)
                picked.append(("선택한 문서" if h.document.id in chosen else "안건 관련 문서", h.document, h.chunk, h.snippet))
    for did in chosen:
        if all(p[1].id != did for p in picked):
            d = db.get(KnowledgeDocument, did)
            if d is not None and d.project_id == b.project_id:
                picked.append(("선택한 문서", d, None, ""))
    for label, d, chunk, snippet in picked[: LIMITS["related_documents"]]:
        loc = ks.location_label(chunk.location) if chunk is not None else "문서"
        link = {"type": "document", "document_id": d.id, "chunk_id": chunk.id} if chunk is not None else {"type": "document", "document_id": d.id, "chunk_id": ""}
        ref = src.add(f"doc:{d.id}", "DOCUMENT", f"문서: {d.title} ({loc})", (chunk.text if chunk is not None else d.title), d.uploaded_at.date().isoformat(), link)
        sections["related_documents"].append({"text": f"{d.title} · {loc}" + (f" — {snippet}" if snippet else ""), "refs": [ref], "tag": label})

    # questions straight from the records
    if last:
        for chk in by_id[last]["next_checks"]:
            ref = src.add(f"chk:{last}:{chk}", "MEETING", f"다음 회의 확인 사항 — {mtitle(last)}", chk, by_id[last]["date"], meeting_link(last))
            sections["record_questions"].append({"text": f"지난 회의에서 확인하기로 한 사항: {chk}", "refs": [ref]})
    for item, t in zip(sections["overdue_tasks"], sorted(overdue, key=rank), strict=False):
        sections["record_questions"].append({"text": f"‘{t['task']}’ 업무가 기한을 넘겼습니다. 현재 진행 상황과 새 일정은?", "refs": item["refs"]})
    for f in [f for f in snap["findings"] if f["meeting_id"] in before_ids and f["type"] == "NEEDS_CONFIRMATION" and f["target_type"] == "TASK"][:3]:
        ref = src.add(f"f:{f['id']}", "FINDING", f"연속성 분석 — {mtitle(f['meeting_id'])}", f"확인 필요: {f['subject']}", by_id.get(f["meeting_id"], {}).get("date"),
                      meeting_link(f["meeting_id"]))
        sections["record_questions"].append({"text": f"‘{f['subject']}’의 진행 상태가 지난 회의에서 확인되지 않았습니다.", "refs": [ref]})
    sections["record_questions"] = sections["record_questions"][: LIMITS["record_questions"]]

    out = {k: {"title": TITLES[k], "items": v} for k, v in sections.items()}
    return out, src.items, fp


# ---- AI questions / agenda -----------------------------------------------------------------------------


class _Item(BaseModel):
    text: str = Field(description="한 문장")
    refs: list[str] = Field(default_factory=list, description="근거 번호 예: ['S3','S5']")


class _AI(BaseModel):
    questions: list[_Item] = Field(default_factory=list, max_length=8)
    agenda: list[_Item] = Field(default_factory=list, max_length=6)


def _block(sources: list[dict]) -> str:
    return "<project_records>\n" + "\n".join(f"[{s['ref']}] {sanitize(s['title'], 120)}" + (f" | {s['date']}" if s["date"] else "") + f" | {s['text']}"
                                            for s in sources) + "\n</project_records>"


def ai_part(db: Session, b: MeetingBriefing, sections: dict, sources: list[dict], chat=None) -> tuple[dict, list[str]]:
    """{'questions': [...], 'agenda': [...]} with only items whose citations check out."""
    notes: list[str] = []
    if not sources:
        return {"questions": [], "agenda": []}, ["과거 기록이 없어 AI 질문·안건을 만들지 않았습니다."]
    from app.ai import registry  # noqa: PLC0415

    model, _ = settings_service.llm_model(db)
    user = (f"회의 예정일: {b.scheduled_date or '-'}\n안건: {', '.join(sanitize(a, 120) for a in (b.agenda or [])) or '(없음)'}\n"
            f"참석자: {', '.join(sanitize(a, 40) for a in (b.attendees or [])) or '(미정)'}\n\n{_block(sources)}\n\n"
            "이번 회의에서 확인할 질문과 추천 안건을 근거 번호와 함께 쓰세요.")
    call = chat or registry.llm().chat_json
    result, _ = call(system=prompt_service.render("briefing_system"), user=user, schema=_AI, model=model, purpose="briefing")
    refs = {s["ref"]: s for s in sources}
    pool = {s["ref"]: f"{s['text']} {s['date'] or ''}" for s in sources}

    def keep(items: list[_Item], what: str) -> list[dict]:
        out = []
        for it in items:
            good = [r.strip().strip("[]") for r in it.refs if r.strip().strip("[]") in refs]
            text = verify.REF.sub("", it.text).strip()
            if not text:
                continue
            if not good:
                notes.append(f"근거 번호가 없거나 잘못된 {what}을(를) 뺐습니다: {text[:60]}")
                continue
            cited = verify.dates_in(" ".join(pool[r] for r in good))
            unknown = [d for d in verify.dates_in(text) if not verify._known(d, cited)]  # noqa: SLF001
            if unknown:
                notes.append(f"근거 기록에 없는 날짜가 들어간 {what}을(를) 뺐습니다: {text[:60]}")
                continue
            out.append({"text": text, "refs": list(dict.fromkeys(good))})
        return out

    return {"questions": keep(result.questions, "질문"), "agenda": keep(result.agenda, "추천 안건")}, notes


# ---- lifecycle ---------------------------------------------------------------------------------------------


def _input_hash(agenda: list[str], attendees: list[str], docs: list[str], sched: date | None, meeting_id: str | None) -> str:
    return hashlib.sha1(json.dumps([agenda, attendees, sorted(docs), sched.isoformat() if sched else None, meeting_id], ensure_ascii=False).encode()).hexdigest()


def create(db: Session, project_id: str, *, scheduled_date: date | None, agenda: list[str], attendees: list[str], document_ids: list[str],
           meeting_id: str | None, by: str) -> tuple[MeetingBriefing, bool]:
    """(briefing, reused). Sections are built now; the AI part is queued."""
    if db.get(Project, project_id) is None:
        raise BriefingError("프로젝트를 찾을 수 없습니다.", 404)
    agenda = [a.strip() for a in agenda if a and a.strip()][:20]
    attendees = [a.strip() for a in attendees if a and a.strip()][:50]
    for did in document_ids:
        d = db.get(KnowledgeDocument, did)
        if d is None or d.project_id != project_id:
            raise BriefingError("관련 문서는 같은 프로젝트의 문서만 고를 수 있습니다.", 422)
    if meeting_id:
        from app.models import Meeting  # noqa: PLC0415

        m = db.get(Meeting, meeting_id)
        if m is None or m.project_id != project_id:
            raise BriefingError("브리핑할 회의는 같은 프로젝트의 회의여야 합니다.", 422)
        scheduled_date = scheduled_date or m.meeting_date
    sched = scheduled_date or date.today()
    ih = _input_hash(agenda, attendees, document_ids, sched, meeting_id)
    fp = project_fingerprint(db, project_id, sched)
    candidates = db.scalars(select(MeetingBriefing).where(MeetingBriefing.project_id == project_id, MeetingBriefing.fingerprint == fp,
                                                          MeetingBriefing.status.in_(("READY", "PENDING"))).order_by(MeetingBriefing.created_at.desc()))
    for same in candidates:
        if (same.content or {}).get("input_hash") == ih:
            return same, True
    b = MeetingBriefing(project_id=project_id, meeting_id=meeting_id, scheduled_date=sched, agenda=agenda, attendees=attendees, document_ids=document_ids,
                        created_by=by, status="PENDING")
    db.add(b)
    db.flush()
    sections, sources, fp = build_sections(db, b)
    b.content = {"sections": sections, "ai": None, "input_hash": ih}
    b.sources, b.fingerprint, b.message = sources, fp, "AI 질문·추천 안건 작성 대기 중"
    db.commit()
    if not sources:
        b.content = b.content | {"ai": {"questions": [], "agenda": []}}
        b.status, b.notes, b.message = "READY", ["과거 기록이 없어 AI 질문·안건을 만들지 않았습니다."], None
        db.commit()
        return b, False
    background_jobs.enqueue(db, JOB_KIND, payload={"briefing_id": b.id}, project_id=project_id, target_type="briefing", target_id=b.id,
                            dedupe_key=f"briefing:{b.id}", created_by=by)
    return b, False


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    bid = (ctx.job.payload or {}).get("briefing_id")
    b = ctx.db.get(MeetingBriefing, bid) if bid else None
    if b is None:
        raise background_jobs.JobFailed("브리핑을 찾을 수 없습니다.")
    ctx.progress(20, "AI 질문·안건 작성 중")
    try:
        ai, notes = ai_part(ctx.db, b, (b.content or {}).get("sections", {}), b.sources or [])
        b.status, b.message = "READY", None
    except llm_service.LLMError as exc:
        ai, notes = {"questions": [], "agenda": []}, [f"AI 질문·안건을 만들지 못했습니다({exc}). 기록 기반 내용은 그대로 볼 수 있고, ‘다시 생성’으로 다시 시도할 수 있습니다."]
        b.status, b.message = "READY", None
    b.content = dict(b.content or {}) | {"ai": ai}
    b.notes, b.updated_at = notes or None, utcnow()
    ctx.db.commit()
    return {"questions": len(ai["questions"]), "agenda": len(ai["agenda"])}


background_jobs.register(JOB_KIND, run_job)


def regenerate(db: Session, b: MeetingBriefing, by: str) -> MeetingBriefing:
    """A new briefing with the same inputs on the current records (the old one stays as it was)."""
    nb, _ = create(db, b.project_id, scheduled_date=b.scheduled_date, agenda=b.agenda, attendees=b.attendees, document_ids=b.document_ids,
                   meeting_id=b.meeting_id, by=by)
    return nb


def is_stale(db: Session, b: MeetingBriefing) -> bool:
    return b.fingerprint != project_fingerprint(db, b.project_id, b.scheduled_date or date.today())
