"""PI-5: decision certainty and decision threads (same subject over time) with changes and conflicts.

Certainty of one decision — wording rules first (the speaker's own words beat the minutes' sentence):

    DEFERRED   보류 · 유보 · 미정 · 추후 결정 · 다음 회의에서 결정 …
    PROPOSED   확정은 아니고 · 검토해 보죠 · 제안 · 방안 · 어떨까요 · 잠정 …
    CONFIRMED  확정했습니다 · 하기로 했습니다 · 합의 · 승인 · "…로 한다/합니다" …
    UNKNOWN    none of these → the local LLM may suggest one (shown as "AI 추정", never counted as confirmed)

A decision the user approved into the project (project_decisions, CONFIRMED) is CONFIRMED (by APPROVED);
a user's own correction (by USER) wins over everything and survives rebuilds.

Threads: a project's decisions in date order, grouped by subject (rules.same_topic, or an approved
change's previous_decision_id). Along the CONFIRMED items of a thread:
    values differ + change wording (or approved change)  → a CHANGE (counted, with the sentence as its reason)
    values differ, no change wording                     → a CONFLICT
State: CONFIRMED · CONFLICT · UNSETTLED (re-discussed / on hold after a confirmed item, or only an AI guess)
· PROPOSED (only proposals — never treated as the final decision) · DEFERRED.

Nothing here changes a decision record: threads are a derived index rebuilt from the records.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.intelligence import rules
from app.models import DecisionThread, DecisionThreadItem, Meeting, MeetingMinutes, ProjectDecision, utcnow
from app.services import background_jobs, llm_service, prompt_service, settings_service

log = logging.getLogger(__name__)

JOB_KIND = "decision_certainty"
CERTAINTIES = ("CONFIRMED", "PROPOSED", "DEFERRED", "UNKNOWN")
CERTAINTY_LABEL = {"CONFIRMED": "확정", "PROPOSED": "제안·검토", "DEFERRED": "보류", "UNKNOWN": "판단 보류"}
STATE_LABEL = {"CONFIRMED": "확정", "CONFLICT": "충돌", "UNSETTLED": "확인 필요", "PROPOSED": "제안만 있음", "DEFERRED": "보류"}
TRUSTED = ("RULE", "APPROVED", "USER")  # sources whose CONFIRMED counts; "AI" never does on its own

_DEFERRED = re.compile(r"보류|유보|미정|추후\s*(?:에\s*)?(?:논의|결정|검토|확정|정하)|다음\s*(?:회의|주|번|미팅)(?:에서|에|때)\s*(?:다시\s*)?(?:논의|결정|확정|보|검토|정하)|"
                       r"(?:결정|확정)하지\s*않|(?:결정|확정)(?:을|은)?\s*(?:미루|미뤄|연기)")
_NOT_CONFIRMED = re.compile(r"확정(?:은|이)?\s*(?:아니|안\s*(?:됐|되었|된)|되지\s*않|전이)|아직\s*(?:결정|확정)(?:은|이)?\s*(?:안|되지|하지|전)|"
                            r"결정(?:은|이)?\s*(?:아니|안\s*(?:됐|되었)|되지\s*않)")
_STRONG = re.compile(r"확정(?:했|하였|됐|되었|한다|합니다|하겠|입니다|함|이다|된\s*사항)|하기로\s*(?:했|하였|합의|결정|정했|함)|"
                     r"(?:으로|로)\s*(?:결정|합의)(?:했|하였|됐|되었|함|합니다)|합의(?:했|하였|됐|되었|함|합니다)|승인(?:했|하였|됐|되었|함|합니다)|정리(?:됐|되었)습니다|정리된\s*걸로|결정(?:했|하였|됐|되었|됨|함|합니다|한다|하겠|이\s*났|을\s*내렸)")
_PROPOSED = re.compile(r"검토(?:해|하자|하기로|중|해\s*보|할\s*예정|가\s*필요|\s*필요)|제안|고려|어떨까|어떻습니까|어때요|하면\s*좋겠|좋을\s*것\s*같|방안|가능성|"
                       r"의견|할\s*수도|잠정|가안|초안|하자는|할까요|할까|해\s*보(?:죠|자|겠|는)|생각해\s*보|건의|협의\s*중|논의\s*중|것\s*같습니다|"
                       r"듯(?:합니다|해요|하다|싶|하네요)|것\s*같(?:아요|은데|네요|다)|싶은데|싶습니다|(?:않|아니)나\s*싶|아닐까|봐야|볼\s*필요|(?:결정|확정|확인|논의|협의)(?:이|가)?\s*필요|일단은?\s*.{0,20}(?:으로|로)\s*두")
_WEAK = re.compile(r"(?:한다|합니다|하겠습니다|하겠다|했다|했습니다|정했|통일|적용|사용|진행)\s*[.!]?\s*$|(?:으로|로)\s*(?:한다|합니다|간다|갑니다)")


def classify(text: str) -> tuple[str, str | None]:
    """(certainty, the words that decided it) from wording alone."""
    t = (text or "").strip()
    if not t:
        return "UNKNOWN", None
    for label, pat in (("DEFERRED", _DEFERRED), ("PROPOSED", _NOT_CONFIRMED), ("CONFIRMED", _STRONG), ("PROPOSED", _PROPOSED), ("CONFIRMED", _WEAK)):
        if m := pat.search(t):
            return label, m.group(0).strip()
    return "UNKNOWN", None


def certainty_of(content: str, evidence: str | None) -> tuple[str, str, str | None]:
    """(certainty, where: EVIDENCE|CONTENT, words). The speaker's words first: minutes sentences are often rewritten as '…한다'."""
    if evidence and evidence.strip() and evidence.strip() != (content or "").strip():
        c, w = classify(evidence)
        if c != "UNKNOWN":
            return c, "EVIDENCE", w
    c, w = classify(content)
    return c, "CONTENT", w


def values_of(text: str) -> dict[str, list[str]]:
    v = rules._values(text)  # noqa: SLF001 - one notion of "the values of a sentence"
    return {k: sorted(s) for k, s in v.items()}


def _vset(d: dict) -> dict[str, set[str]]:
    return {k: set(d.get(k) or []) for k in ("date", "week", "num", "neg")}


# ---- collect -------------------------------------------------------------------------------

@dataclass
class _Dec:
    ref: str
    meeting: Meeting
    content: str
    evidence: str
    ts: str | None
    approved: bool = False
    prev_ref: str | None = None  # an approved change's previous decision
    order: int = 0


def _collect(db: Session, project_id: str) -> list[_Dec]:
    meetings = list(db.scalars(select(Meeting).where(Meeting.project_id == project_id).order_by(Meeting.meeting_date, Meeting.created_at)))
    if not meetings:
        return []
    mns = {mn.meeting_id: mn for mn in db.scalars(select(MeetingMinutes).where(MeetingMinutes.meeting_id.in_([m.id for m in meetings])))}
    pds = list(db.scalars(select(ProjectDecision).where(ProjectDecision.project_id == project_id, ProjectDecision.review_status == "CONFIRMED")))
    by_pd: dict[str, _Dec] = {}
    out: list[_Dec] = []
    for m in meetings:
        here: list[_Dec] = []
        mn = mns.get(m.id)
        for n, d in enumerate((mn.decisions if mn else None) or []):
            if d.get("content"):
                here.append(_Dec(f"minutes:{m.id}:decision:{n}", m, d["content"], d.get("evidence") or "", d.get("timestamp")))
        for pd in (p for p in pds if p.meeting_id == m.id):
            same = next((x for x in here if x.content.strip() == pd.decision_content.strip()), None)
            if same is None:
                same = _Dec(pd.id, m, pd.decision_content, pd.evidence or "", pd.source_timestamp)
                here.append(same)
            same.approved = True
            by_pd[pd.id] = same
            if pd.previous_decision_id:
                same.prev_ref = pd.previous_decision_id  # resolved below (it may be merged into a minutes line)
        out += here
    for x in out:
        if x.prev_ref and x.prev_ref in by_pd:
            x.prev_ref = by_pd[x.prev_ref].ref
    for i, x in enumerate(out):
        x.order = i
    return out


# ---- threads --------------------------------------------------------------------------------

@dataclass
class _Thread:
    items: list[_Dec] = field(default_factory=list)

    def refs(self) -> set[str]:
        return {i.ref for i in self.items}


def group(decs: list[_Dec]) -> list[_Thread]:
    threads: list[_Thread] = []
    for d in decs:
        target = None
        if d.prev_ref:
            target = next((t for t in threads if d.prev_ref in t.refs()), None)
        if target is None:
            best = 0
            for t in threads:
                score = sum(1 for i in t.items if rules.same_topic(d.content, i.content))
                if score > best:
                    target, best = t, score
        if target is None:
            target = _Thread()
            threads.append(target)
        target.items.append(d)
    return threads


def view(items: list[dict]) -> dict:
    """Changes, conflicts, current decision, state and what needs confirming — from stored items (oldest first).
    Item dicts: ref, content, evidence, certainty, by, values, meeting_id, meeting_date, approved_change_of."""
    eff = [i for i in items if i["certainty"] == "CONFIRMED" and i["by"] in TRUSTED]
    events: list[dict] = []
    for a, b in zip(eff, eff[1:], strict=False):
        diff = rules._differs(_vset(a["values"]), _vset(b["values"]))  # noqa: SLF001
        if not diff:
            continue
        explicit = bool(rules._CHANGE_WORDS.search(f"{b['content']} {b['evidence'] or ''}")) or b.get("approved_change_of") == a["ref"]  # noqa: SLF001
        events.append({"kind": "CHANGE" if explicit else "CONFLICT", "from_ref": a["ref"], "to_ref": b["ref"], "from": a["content"], "to": b["content"],
                       "what": [rules._DIFF_KO[k] for k in diff], "reason": b["evidence"] or b["content"],  # noqa: SLF001
                       "meeting_id": b["meeting_id"], "meeting_date": b["meeting_date"]})
    current = eff[-1] if eff else None
    last = items[-1] if items else None
    needs: list[str] = []
    if events and events[-1]["kind"] == "CONFLICT" and current is not None and events[-1]["to_ref"] == current["ref"]:
        state = "CONFLICT"
        needs.append(f"최근 확정 결정이 이전 결정과 {'·'.join(events[-1]['what'])} 값이 다르지만 변경한다는 표현이 없습니다. 어느 쪽이 유효한지 확인이 필요합니다.")
    elif current is None:
        ai_conf = any(i["certainty"] == "CONFIRMED" and i["by"] == "AI" for i in items)
        if ai_conf:
            state = "UNSETTLED"
            needs.append("AI는 확정으로 추정했지만 표현 근거가 없습니다. 확정 여부를 직접 확인하세요.")
        elif last is not None and last["certainty"] == "DEFERRED":
            state = "DEFERRED"
            needs.append("보류된 결정입니다. 언제 다시 정할지 확인이 필요합니다.")
        elif any(i["certainty"] == "PROPOSED" for i in items):
            state = "PROPOSED"
            needs.append("제안·검토만 있었고 확정된 적이 없습니다. 최종 결정으로 보지 않습니다.")
        else:
            state = "UNSETTLED"
            needs.append("확정 여부를 표현으로 판단할 수 없습니다.")
    else:
        later = [i for i in items[items.index(current) + 1:]]
        moving = [i for i in later if i["certainty"] == "DEFERRED" or rules._differs(_vset(current["values"]), _vset(i["values"]))]  # noqa: SLF001
        if moving:
            state = "UNSETTLED"
            needs.append(f"확정 이후 {moving[-1]['meeting_date']} 회의에서 다시 {'보류' if moving[-1]['certainty'] == 'DEFERRED' else '다른 값이 제안'}되었습니다. 최신 발언이지만 확정되지 않았습니다.")
        else:
            state = "CONFIRMED"
    return {"state": state, "change_count": sum(1 for e in events if e["kind"] == "CHANGE"), "events": events,
            "current_ref": current["ref"] if current else None, "needs": needs}


def _item_dict(it: DecisionThreadItem) -> dict:
    v = it.values or {}
    return {"ref": it.source_ref, "content": it.content, "evidence": it.evidence, "certainty": it.certainty, "by": v.get("by", "RULE"),
            "values": v.get("v", {}), "meeting_id": it.meeting_id, "meeting_date": it.meeting_date.isoformat() if it.meeting_date else None,
            "approved_change_of": v.get("change_of")}


def thread_view(db: Session, t: DecisionThread) -> tuple[list[DecisionThreadItem], dict]:
    items = list(db.scalars(select(DecisionThreadItem).where(DecisionThreadItem.thread_id == t.id).order_by(DecisionThreadItem.position)))
    return items, view([_item_dict(i) for i in items])


def rebuild(db: Session, project_id: str) -> dict[str, int]:
    """Re-derives the project's threads. Keeps the user's certainty corrections and AI suggestions for unchanged sentences.
    SI-M: one rebuild of a project at a time (API requests and the worker alike, engine.project_lock)."""
    from app.intelligence import engine  # noqa: PLC0415

    with engine.project_lock(db, project_id, "decision_threads"):
        return _rebuild(db, project_id)


def _rebuild(db: Session, project_id: str) -> dict[str, int]:
    decs = _collect(db, project_id)
    groups = group(decs)
    old_threads = {t.id: t for t in db.scalars(select(DecisionThread).where(DecisionThread.project_id == project_id).execution_options(populate_existing=True))}
    old_items = (list(db.scalars(select(DecisionThreadItem).where(DecisionThreadItem.thread_id.in_(old_threads)).execution_options(populate_existing=True)))
                 if old_threads else [])
    keep_meta = {(i.source_ref, i.content): (i.certainty, i.values or {}) for i in old_items if (i.values or {}).get("by") in ("USER", "AI") or (i.values or {}).get("ai_checked")}
    first_of = {i.thread_id: i.source_ref for i in old_items if i.position == 0}
    by_first = {ref: old_threads[tid] for tid, ref in first_of.items() if tid in old_threads}
    used: set[str] = set()
    now = utcnow()
    counts: dict[str, int] = {}
    for g in groups:
        t = by_first.get(g.items[0].ref)
        if t is None or t.id in used:
            t = DecisionThread(project_id=project_id, topic=g.items[0].content[:300])
            db.add(t)
            db.flush()
        used.add(t.id)
        existing = {i.source_ref: i for i in old_items if i.thread_id == t.id}
        dicts = []
        for pos, d in enumerate(g.items):
            cert, where, words = certainty_of(d.content, d.evidence)
            meta: dict = {"by": "RULE", "why": words, "where": where}
            if d.approved and cert != "DEFERRED":
                cert, meta = "CONFIRMED", {"by": "APPROVED", "why": "사용자가 프로젝트 결정으로 승인", "where": "APPROVAL"}
            kept = keep_meta.get((d.ref, d.content))
            if kept and kept[1].get("by") == "USER":
                cert, meta = kept[0], {k: kept[1][k] for k in ("by", "why", "where") if k in kept[1]}
            elif kept and kept[1].get("by") == "AI" and cert == "UNKNOWN":
                cert, meta = kept[0], {k: kept[1][k] for k in ("by", "why", "where") if k in kept[1]}
            if kept and kept[1].get("ai_checked") and cert == "UNKNOWN":
                meta["ai_checked"] = True
            meta["v"] = values_of(f"{d.content}")
            if d.prev_ref:
                meta["change_of"] = d.prev_ref
            it = existing.pop(d.ref, None)
            fields = dict(meeting_id=d.meeting.id, content=d.content, certainty=cert, values=meta, evidence=d.evidence or None,
                          timestamp=d.ts if d.ts and d.ts != "미확인" else None, meeting_date=d.meeting.meeting_date, position=pos)
            if it is None:
                it = DecisionThreadItem(thread_id=t.id, source_ref=d.ref, **fields)
                db.add(it)
            else:
                for k, v in fields.items():
                    setattr(it, k, v)
            dicts.append({"ref": d.ref, "content": d.content, "evidence": d.evidence, "certainty": cert, "by": meta["by"], "values": meta["v"],
                          "meeting_id": d.meeting.id, "meeting_date": d.meeting.meeting_date.isoformat(), "approved_change_of": d.prev_ref})
        for gone in existing.values():  # derived index rows of sentences no longer in this thread
            db.delete(gone)
        v = view(dicts)
        t.topic = g.items[0].content[:300]
        t.state, t.change_count = v["state"], v["change_count"]
        t.first_meeting_id, t.latest_meeting_id = g.items[0].meeting.id, g.items[-1].meeting.id
        t.active, t.updated_at = True, now
        counts[t.state] = counts.get(t.state, 0) + 1
    for tid, t in old_threads.items():
        if tid not in used and t.active:
            t.active, t.updated_at = False, now
    db.commit()
    return counts


def rebuild_safely(db: Session, project_id: str | None, *, enqueue_ai: bool = True) -> None:
    if not project_id:
        return
    try:
        rebuild(db, project_id)
        if enqueue_ai:
            enqueue_ai_check(db, project_id)
    except Exception:  # noqa: BLE001 - never breaks the flow that called it
        db.rollback()
        log.exception("Decision threads rebuild failed for project %s", project_id)


# ---- local LLM: a suggestion for sentences the wording rules cannot judge ----------------------------

class _AIItem(BaseModel):
    ref: str = Field(max_length=10)
    certainty: str = Field(max_length=12)
    quote: str = Field(default="", max_length=300)


class _AIOut(BaseModel):
    items: list[_AIItem] = Field(default_factory=list, max_length=60)


def _unchecked(db: Session, project_id: str) -> list[DecisionThreadItem]:
    q = (select(DecisionThreadItem).join(DecisionThread, DecisionThread.id == DecisionThreadItem.thread_id)
         .where(DecisionThread.project_id == project_id, DecisionThread.active.is_(True), DecisionThreadItem.certainty == "UNKNOWN"))
    return [i for i in db.scalars(q) if (i.values or {}).get("by", "RULE") == "RULE" and not (i.values or {}).get("ai_checked")]


def enqueue_ai_check(db: Session, project_id: str) -> None:
    if not _unchecked(db, project_id):
        return
    try:
        background_jobs.enqueue(db, JOB_KIND, payload={"project_id": project_id}, project_id=project_id, target_type="project", target_id=project_id,
                                dedupe_key=f"{JOB_KIND}:{project_id}")
    except background_jobs.DuplicateJobError:
        pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def ai_check(db: Session, project_id: str, chat=None) -> dict[str, int]:
    """Asks the local LLM about UNKNOWN sentences. Kept only with a quote that really is in that sentence."""
    from app.agents.project_memory_agent import sanitize  # noqa: PLC0415
    from app.ai import registry  # noqa: PLC0415

    items = _unchecked(db, project_id)[:40]
    if not items:
        return {"asked": 0, "kept": 0}
    refs = {f"D{n + 1}": it for n, it in enumerate(items)}
    block = "\n".join(f"[{r}] 회의록 문장: {sanitize(it.content, 300)} | 원문 발언: {sanitize(it.evidence or '-', 300)}" for r, it in refs.items())
    model, _ = settings_service.llm_model(db)
    call = chat or registry.llm().chat_json
    out, _ = call(system=prompt_service.render("decision_certainty"), user=f"<decisions>\n{block}\n</decisions>\n각 문장의 확정 여부를 판단하세요.",
                  schema=_AIOut, model=model, purpose="decision_certainty")
    kept = 0
    for a in out.items:
        it = refs.get(a.ref)
        if it is None:
            continue
        v = dict(it.values or {})
        v["ai_checked"] = True
        quote = _norm(a.quote)
        if a.certainty in ("CONFIRMED", "PROPOSED", "DEFERRED") and len(quote) >= 2 and (quote in _norm(it.content) or quote in _norm(it.evidence or "")):
            it.certainty = a.certainty
            v.update({"by": "AI", "why": a.quote.strip()[:300], "where": "AI"})
            kept += 1
        it.values = v
    for it in items:  # asked, even if the model skipped it: do not ask again for the same sentence
        if not (it.values or {}).get("ai_checked"):
            it.values = dict(it.values or {}) | {"ai_checked": True}
    db.commit()
    rebuild(db, project_id)
    return {"asked": len(items), "kept": kept}


def run_job(ctx: background_jobs.Ctx) -> dict | None:
    pid = (ctx.job.payload or {}).get("project_id")
    if not pid:
        raise background_jobs.JobFailed("프로젝트가 지정되지 않았습니다.")
    ctx.progress(30, "결정 확정 여부 확인 중")
    try:
        return ai_check(ctx.db, pid)
    except llm_service.LLMError as exc:
        raise background_jobs.JobFailed(f"로컬 AI 확인 실패: {exc}") from exc


background_jobs.register(JOB_KIND, run_job)


def set_certainty(db: Session, item_id: str, certainty: str, by: str) -> DecisionThreadItem:
    """The user's own judgement of one sentence (kept across rebuilds while the sentence is unchanged)."""
    it = db.get(DecisionThreadItem, item_id)
    if it is None:
        raise LookupError("결정 항목을 찾을 수 없습니다.")
    if certainty not in CERTAINTIES:
        raise ValueError("알 수 없는 확정 여부입니다.")
    it.certainty = certainty
    it.values = dict(it.values or {}) | {"by": "USER", "why": f"{by}이(가) 직접 지정", "where": "USER"}
    db.commit()
    t = db.get(DecisionThread, it.thread_id)
    if t is not None:
        rebuild(db, t.project_id)
    return it
