"""Continuity analysis (PHASE 8-6): how this meeting relates to the project's earlier meetings.

The LLM proposes links (`continuity` in its JSON) between [P#] past records and this
meeting. Nothing is trusted as is:

* the [P#] must exist and be of the right kind (a task update must point at a task …)
* the evidence must be found in THIS meeting's transcript — past text is not evidence
* a status needs words that say so ("완료/끝났다" for COMPLETED, "늦어진다/미뤄" for DELAYED …);
  otherwise it is UNCONFIRMED (rule 2: no completion without evidence)
* earlier open tasks that were not mentioned are listed as UNCONFIRMED, never closed
* a task of this meeting that is the same work as an earlier one is linked to it
  (related_action_item_id) instead of counting as new (rule 5)

The result is analysis only. Changing an earlier task/decision/issue happens through
proposals the user approves (memory_service).
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from sqlalchemy import select

from app.agents import review_agent
from app.agents.llm_schemas import LLMContinuity
from app.agents.project_memory_agent import REF, PastContext
from app.schemas.meeting import CLOSED_ACTION_STATUSES, MinutesUpdate
from app.services import history_search
from app.services.stt_service import Segment

TASK_TYPES = ("ACTION_ITEM",)
DECISION_TYPES = ("DECISION", "PROJECT_DECISION")
ISSUE_TYPES = ("OPEN_ISSUE", "PROJECT_ISSUE", "NEXT_CHECK")
# Words that must appear in the quoted evidence for a status to be accepted.
CUES = {
    "COMPLETED": re.compile(r"완료|끝났|끝냈|끝내|마쳤|마무리|해결|통과|처리[했됐]|다\s*했|반영했|배포했|받았|보냈|제출했"),
    # explicit delay words only: "아직 못 했다" is not-done-yet, not necessarily late
    "DELAYED": re.compile(r"늦어|늦춰|늦췄|지연|밀렸|밀리|밀었|밀어|미뤄|미뤘|미루|미룬|연기|순연"),
    "CANCELLED": re.compile(r"취소|철회|중단|하지\s*않기로|안\s*하기로|빼기로|없던\s*일"),
    "ON_HOLD": re.compile(r"보류|홀드|잠시\s*멈|중지|대기"),
    "RESOLVED": re.compile(r"해결|정했|정하|결정|확정|정리[됐했]|마무리|완료|끝났"),
}


LABEL = {"COMPLETED": "완료", "IN_PROGRESS": "진행 중", "DELAYED": "지연", "ON_HOLD": "보류", "CANCELLED": "취소", "RESOLVED": "해결",
         "UNRESOLVED": "미해결", "REAFFIRMED": "유지", "CHANGED": "변경"}


CHANGE_CUE = re.compile(r"바꾸|바꿔|바꿨|변경|대신|에서\s*\S+(?:으로|로)\s*(?:하기로|정하|통일)")
KEEP_CUE = re.compile(r"유지|그대로|변경\s*없|변함\s*없")
NEGATION = re.compile(r"아직|못\s*했|못했|않았|안\s*됐|안\s*끝|미완료|덜\s*됐")


def _mentions_task(sentence: str, task: str, share: float = 0.6) -> bool:
    """The sentence talks about this task: at least `share` of the task's content words appear in it."""
    tw = set(history_search.words(task))
    if not tw:
        return False
    sw = set(history_search.words(sentence))
    hit = len(tw & sw)
    return hit >= min(2, len(tw)) and hit / len(tw) >= share


# Completion closes a task, so its evidence must name the task more fully than other statuses
# (a sentence about one part — "날짜 형식 오류는 해결됐고" — must not close "CheckMATE 오류 재검증").
COMPLETION_SHARE = 0.75


_SENTENCE = re.compile(r"(?<=[.!?。])\s+")


def _naming_sentence(text: str, item: str, share: float = 0.6) -> str | None:
    """The first sentence of `text` that names `item` (most of its content words)."""
    return next((x.strip() for x in _SENTENCE.split(text or "") if x.strip() and _mentions_task(x, item, share)), None)


def _status_from(sentence: str) -> str | None:
    """Status a sentence states about a task, or None. Negated completion is not completion."""
    for status in ("CANCELLED", "ON_HOLD", "DELAYED"):
        if CUES[status].search(sentence):
            return status
    if CUES["COMPLETED"].search(sentence) and not NEGATION.search(sentence):
        return "COMPLETED"
    return None


def _past_meta(r: dict) -> dict:
    return {k: r.get(k) for k in ("meeting_id", "meeting_title", "meeting_date", "source_type", "source_record_id")}


def _same_task(a: str, b: str) -> bool:
    """Same piece of work? Normalised containment, or most content words shared."""
    na, nb = review_agent.norm(a), review_agent.norm(b)
    if len(na) >= 4 and len(nb) >= 4 and (na in nb or nb in na):
        return True
    wa, wb = set(history_search.words(a)), set(history_search.words(b))
    if len(wa & wb) >= 2 and len(wa & wb) / max(1, min(len(wa), len(wb))) >= 0.6:
        return True
    return SequenceMatcher(None, na, nb).ratio() >= 0.75


def analyze(cont: LLMContinuity | None, past: PastContext, segments: list[Segment], minutes: MinutesUpdate) -> tuple[dict, list[str]]:
    """Returns (continuity_analysis, review notes). Links this meeting's tasks to earlier ones in `minutes`."""
    cont = cont or LLMContinuity()
    refs = past.refs
    g = review_agent.Grounding(segments)
    notes: list[str] = []
    out: dict[str, list] = {k: [] for k in (
        "completed_items", "ongoing_items", "delayed_items", "stopped_items", "unconfirmed_items",
        "carried_over_items", "new_items", "changed_decisions", "reaffirmed_decisions",
        "resolved_issues", "unresolved_issues", "next_meeting_agenda",
    )}

    def grounded(evidence: str) -> Segment | None:
        return g.locate(evidence) if evidence and evidence.strip() else None

    def check_ref(ref: str, kinds: tuple[str, ...], what: str) -> dict | None:
        r = refs.get(ref.strip().strip("[]"))
        if r is None:
            notes.append(f"연속성 분석: 존재하지 않는 과거 기록 번호 {ref} ({what}) — 제외")
            return None
        if r["source_type"] not in kinds:
            notes.append(f"연속성 분석: [{ref}]는 {what} 대상이 아닙니다 — 제외")
            return None
        return r

    # ---- this meeting's tasks: continuation of earlier work, or new -------------------------
    past_tasks = [(ref, r) for ref, r in refs.items() if r["source_type"] in TASK_TYPES]
    carried: set[str] = set()
    for a in minutes.action_items:
        body = a.task.removeprefix(review_agent.NEEDS_REVIEW).strip()
        match = next(((ref, r) for ref, r in past_tasks if _same_task(body, r["text"])), None)
        if match:
            ref, r = match
            carried.add(ref)
            a.related_action_item_id = r["source_record_id"]
            a.source_meeting_id = r["meeting_id"]
            out["carried_over_items"].append({"ref": ref, **_past_meta(r), "text": r["text"], "task": body, "assignee": a.assignee, "deadline": a.deadline,
                                              "timestamp": a.timestamp})
        else:
            out["new_items"].append({"task": body, "assignee": a.assignee, "deadline": a.deadline, "timestamp": a.timestamp})

    # ---- earlier tasks: status said in this meeting ------------------------------------------
    # Everything is judged on the ONE sentence that names the item (Whisper segments can hold
    # several sentences about different tasks). The model's label is a hint; the wording decides.
    BUCKET = {"COMPLETED": "completed_items", "IN_PROGRESS": "ongoing_items", "DELAYED": "delayed_items"}
    updated: set[str] = set()

    def record(ref: str, r: dict, status: str, sentence: str, seg: Segment, note: str) -> None:
        updated.add(ref)
        out[BUCKET.get(status, "stopped_items")].append({
            "ref": ref, **_past_meta(r), "text": r["text"], "assignee": r.get("assignee"), "deadline": r.get("deadline"), "previous_status": r.get("status"),
            "status": status, "evidence": sentence, "timestamp": review_agent.fmt_ts(seg.start), "note": note,
        })

    def completion_ok(ref: str, r: dict, sentence: str) -> bool:
        return ref not in carried and _mentions_task(sentence, r["text"], COMPLETION_SHARE)

    for u in cont.action_updates:
        r = check_ref(u.ref, TASK_TYPES, "업무 상태")
        if r is None or u.ref in updated:
            continue
        seg = grounded(u.evidence)
        label = LABEL.get(u.status, u.status)
        if seg is None:
            notes.append(f"연속성 분석: [{u.ref}] '{r['text']}'의 상태({label}) 근거가 이번 회의 전사문에 없어 '확인 필요'로 둡니다.")
            continue
        sentence = _naming_sentence(u.evidence, r["text"]) or _naming_sentence(seg.text, r["text"])
        if sentence is None:
            notes.append(f"연속성 분석: [{u.ref}] '{r['text']}'의 근거 문장이 이 업무를 가리키지 않아 제외했습니다: \"{u.evidence.strip()}\"")
            continue
        status = _status_from(sentence) or u.status
        if status != u.status:
            notes.append(f"연속성 분석: [{u.ref}] '{r['text']}'을(를) '{label}'(으)로 분류했지만 근거 문장은 '{LABEL.get(status, status)}'을(를) 말하고 있어 바로잡았습니다.")
        elif CUES.get(status) and not CUES[status].search(sentence):
            notes.append(f"연속성 분석: [{u.ref}] '{r['text']}'을(를) '{label}'(으)로 볼 표현이 근거 문장에 없어 '확인 필요'로 둡니다: \"{sentence}\"")
            continue
        if status == "COMPLETED" and not completion_ok(u.ref, r, sentence):
            why = "같은 업무가 이번 회의에서 다시 배정되어" if u.ref in carried else "완료 근거 문장이 이 업무를 분명히 가리키지 않아"
            notes.append(f"연속성 분석: [{u.ref}] '{r['text']}'은(는) {why} 완료로 보지 않습니다 ('확인 필요').")
            continue
        record(u.ref, r, status, sentence, seg, u.note.strip())

    # Rule-based complement: a sentence of THIS meeting that names the earlier task and says
    # it is done/late/cancelled. The evidence is that transcript sentence.
    for ref, r in past_tasks:
        if ref in updated or (r.get("status") or "") in CLOSED_ACTION_STATUSES:
            continue
        for seg in segments:
            sentence = _naming_sentence(seg.text, r["text"])
            status = _status_from(sentence) if sentence else None
            if status is None or (status == "COMPLETED" and not completion_ok(ref, r, sentence)):
                continue
            record(ref, r, status, sentence, seg, "전사문 문장에서 자동 확인")
            break

    for ref, r in refs.items():  # earlier open tasks nobody talked about: status unknown, never closed
        if r["source_type"] in TASK_TYPES and ref not in updated and ref not in carried and (r.get("status") or "") not in CLOSED_ACTION_STATUSES:
            out["unconfirmed_items"].append({"ref": ref, **_past_meta(r), "text": r["text"], "assignee": r.get("assignee"), "deadline": r.get("deadline"),
                                             "previous_status": r.get("status"), "status": "UNCONFIRMED"})

    # ---- earlier decisions ----------------------------------------------------------------
    seen: set[str] = set()

    def decision_item(ref: str, r: dict, change: str, after: str, sentence: str, seg: Segment, note: str = "") -> None:
        seen.add(ref)
        item = {"ref": ref, **_past_meta(r), "before": r["text"], "after": after if change == "CHANGED" else r["text"], "change": change,
                "evidence": sentence, "timestamp": review_agent.fmt_ts(seg.start), "note": note}
        (out["reaffirmed_decisions"] if change == "REAFFIRMED" else out["changed_decisions"]).append(item)

    def wording(sentence: str) -> str | None:
        if NEGATION.search(sentence):
            return None
        return "CHANGED" if CHANGE_CUE.search(sentence) else "REAFFIRMED" if KEEP_CUE.search(sentence) else None

    for c in cont.decision_changes:
        r = check_ref(c.ref, DECISION_TYPES, "결정 변경")
        if r is None or c.ref in seen:
            continue
        seg = grounded(c.evidence)
        if seg is None:
            notes.append(f"연속성 분석: 이전 결정 [{c.ref}] '{r['text']}'의 '{LABEL.get(c.change, c.change)}' 근거가 이번 회의 전사문에 없어 제외했습니다.")
            continue
        sentence = _naming_sentence(c.evidence, r["text"], 0.5) or _naming_sentence(seg.text, r["text"], 0.5)
        if sentence is None:
            notes.append(f"연속성 분석: 이전 결정 [{c.ref}]의 근거 문장이 이 결정을 가리키지 않아 제외했습니다: \"{c.evidence.strip()}\"")
            continue
        change = c.change
        said = wording(sentence)
        if change in ("CANCELLED", "ON_HOLD"):
            if not CUES[change].search(sentence):
                notes.append(f"연속성 분석: 이전 결정 [{c.ref}]을(를) '{LABEL[change]}'(으)로 볼 표현이 근거 문장에 없어 제외했습니다.")
                continue
        elif said is None:
            notes.append(f"연속성 분석: 이전 결정 [{c.ref}]의 유지·변경을 말하는 표현이 근거 문장에 없어 제외했습니다: \"{sentence}\"")
            continue
        elif said != change:
            notes.append(f"연속성 분석: 이전 결정 [{c.ref}]을(를) '{LABEL.get(change, change)}'(으)로 분류했지만 근거 문장은 '{LABEL[said]}'을(를) 말하고 있어 바로잡았습니다.")
            change = said
        after = c.new_content.strip()
        if change == "CHANGED" and (not after or review_agent.norm(after) == review_agent.norm(r["text"])):
            after = sentence  # the model repeated the old wording: the spoken sentence is the new decision (editable on approval)
        decision_item(c.ref, r, change, after, sentence, seg)

    # Rule-based complement for decisions the model did not mention.
    for ref, r in refs.items():
        if r["source_type"] not in DECISION_TYPES or ref in seen:
            continue
        for seg in segments:
            sentence = _naming_sentence(seg.text, r["text"], 0.5)
            change = wording(sentence) if sentence else None
            if change:
                decision_item(ref, r, change, sentence, sentence, seg, "전사문 문장에서 자동 확인")
                break

    # ---- earlier issues -------------------------------------------------------------------
    touched: set[str] = set()
    for i in cont.issue_updates:
        r = check_ref(i.ref, ISSUE_TYPES, "이슈 상태")
        if r is None or i.ref in touched:
            continue
        seg = grounded(i.evidence)
        sentence = (_naming_sentence(i.evidence, r["text"], 0.5) or _naming_sentence(seg.text, r["text"], 0.5)) if seg else None
        status = i.status
        if sentence is None:
            notes.append(f"연속성 분석: 이전 이슈 [{i.ref}]의 상태 근거를 이번 회의 전사문에서 찾지 못해 '확인 필요'로 둡니다.")
            status = "UNCONFIRMED"
        elif status == "RESOLVED" and (not CUES["RESOLVED"].search(sentence) or NEGATION.search(sentence)):
            notes.append(f"연속성 분석: 이전 이슈 [{i.ref}]이(가) 해결되었다는 표현이 근거 문장에 없어 '확인 필요'로 둡니다.")
            status = "UNCONFIRMED"
        touched.add(i.ref)
        item = {"ref": i.ref, **_past_meta(r), "text": r["text"], "status": status, "evidence": sentence or "",
                "timestamp": review_agent.fmt_ts(seg.start) if sentence and seg else "미확인"}
        (out["resolved_issues"] if status == "RESOLVED" else out["unresolved_issues"]).append(item)
    for ref, r in refs.items():
        if r["source_type"] in ISSUE_TYPES and ref not in touched:
            out["unresolved_issues"].append({"ref": ref, **_past_meta(r), "text": r["text"], "status": "UNCONFIRMED", "evidence": "", "timestamp": "미확인"})

    # ---- suggested agenda (AI recommendation, labelled as such in the UI) --------------------
    for x in cont.next_meeting_agenda[:3]:
        x = REF.sub(lambda m: m.group(0) if f"P{m.group(1)}" in refs else "", x).strip()
        if x:
            out["next_meeting_agenda"].append(x)

    out_dict: dict = {**out, "answers": {}}
    return out_dict, notes


# ---- presentation (PHASE 8-7): computed when the minutes are read --------------------------------

ITEM_BUCKETS = ("completed_items", "ongoing_items", "delayed_items", "stopped_items", "unconfirmed_items", "carried_over_items")
DECISION_BUCKETS = ("changed_decisions", "reaffirmed_decisions")
ISSUE_BUCKETS = ("resolved_issues", "unresolved_issues")


def discussion_links(discussion: list[dict], references: list[dict]) -> list[dict]:
    """Which discussion items of this meeting continue earlier records: an explicit [P#], or the
    item shares most of a past record's content words. Recomputed on read, so it follows edits."""
    by_ref = {r["ref"]: r for r in references}
    out = []
    for i, d in enumerate(discussion):
        text = f"{d.get('topic', '')} {d.get('content', '')}"
        refs = [f"P{m}" for m in REF.findall(text) if f"P{m}" in by_ref]
        words = set(history_search.words(text))
        for r in references:
            if r["ref"] in refs or r.get("source_type") == "SUMMARY":
                continue
            rw = set(history_search.words(r.get("text", "")))
            if len(rw & words) >= 2 and len(rw & words) / max(1, len(rw)) >= 0.5:
                refs.append(r["ref"])
        if refs:
            out.append({"index": i, "refs": [{k: by_ref[x].get(k) for k in ("ref", "meeting_id", "meeting_title", "meeting_date", "source_type", "text")} for x in refs[:3]]})
    return out


def annotate(db, minutes_row) -> dict | None:
    """Continuity for display: adds each earlier record's CURRENT status (what is confirmed now,
    as opposed to what the AI said), whether its source meeting still exists, and discussion links."""
    from app.models import ActionItem, Meeting, ProjectDecision, ProjectIssue  # noqa: PLC0415

    cont = minutes_row.continuity
    if not cont:
        return None
    out = {k: ([dict(x) if isinstance(x, dict) else x for x in v] if isinstance(v, list) else v) for k, v in cont.items() if k != "answers"}
    models = {"ACTION_ITEM": ActionItem, "PROJECT_DECISION": ProjectDecision, "PROJECT_ISSUE": ProjectIssue}
    meeting_ids = {x.get("meeting_id") for k in (*ITEM_BUCKETS, *DECISION_BUCKETS, *ISSUE_BUCKETS) for x in out.get(k, [])}
    existing = set(db.scalars(select(Meeting.id).where(Meeting.id.in_([m for m in meeting_ids if m]))))
    for k in (*ITEM_BUCKETS, *DECISION_BUCKETS, *ISSUE_BUCKETS):
        for x in out.get(k, []):
            x["source_exists"] = x.get("meeting_id") in existing
            model = models.get(x.get("source_type") or "")
            row = db.get(model, x.get("source_record_id")) if model and x.get("source_record_id") else None
            x["current_status"] = row.status if row is not None else None
    refs = (minutes_row.historical_context or {}).get("references") or []
    out["discussion_links"] = discussion_links(minutes_row.discussion_items or [], refs)
    return out
