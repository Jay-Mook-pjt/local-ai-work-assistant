"""What a stored chat answer may still show, and what may still go back to the LLM, after permissions changed.

An answer's provenance = the projects of the records it was made from:
  * every source ([S#], cited or not — they were all in the prompt), checked at the record's CURRENT project (a task whose
    meeting moved, a document moved to another project), else the project stored with the source;
  * the projects its scope named (SESSION / MENTIONED / FOLLOW_UP — a "확인 불가" reply may name them; "ALL" names none).
Answers that used no records (general questions answered without records) have no project; a fixed rule reply counts the
projects its scope names (it may name them, "확인 불가: <프로젝트> · 이번 주에서 …").
A source whose record was deleted is judged by the project stored with it; it is displayed without its link.

Policy
  * Display: an answer whose provenance includes a project the user can no longer SEE (project.view) is withheld whole —
    text, general knowledge, notes and sources (a sentence may mix projects). The question (the user's own words) stays.
  * Follow-up context: a turn goes back to the LLM only if every project of its provenance is still one the user may give
    to AI (ai.context) and, in a conversation fixed to a project, is that project.
  * Unknown provenance (answers stored before sources were recorded: sources and scope both missing): shown with a
    marker, never used as follow-up context; in a conversation fixed to a project the user can no longer see, withheld.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core import access
from app.models import ActionItem, ChatMessage, ChatSession, Defect, KnowledgeDocument, Meeting, Project, Report, TestRun, User, WbsItem

WITHHELD = "이 답변에 쓰인 기록 중 지금은 볼 수 없는 프로젝트의 기록이 있어 내용을 표시하지 않습니다."
NAMED_SCOPES = ("SESSION", "MENTIONED", "FOLLOW_UP")
_WORK_MODEL = {"WBS": WbsItem, "TASK": ActionItem, "DEFECT": Defect, "TEST": TestRun}


@dataclass
class Provenance:
    projects: set[str]
    known: bool  # False = stored before provenance was recorded


NOLINK, FOUND, GONE = "NOLINK", "FOUND", "GONE"


def _current_project(db: Session, link: dict, cache: dict) -> tuple[str, str | None]:
    """(state, project id now) of the record a source links to: FOUND, GONE (deleted) or NOLINK (names no record)."""
    key = str(sorted(link.items()))
    if key in cache:
        return cache[key]
    t = link.get("type")
    obj, pid = None, None
    if t == "meeting" and link.get("meeting_id"):
        obj = db.get(Meeting, link["meeting_id"])
        pid = obj.project_id if obj else None
    elif t == "task" and link.get("task_id"):
        obj = db.get(ActionItem, link["task_id"])
        pid = obj.project_id if obj else None
    elif t == "document" and link.get("document_id"):
        obj = db.get(KnowledgeDocument, link["document_id"])
        pid = obj.project_id if obj else None
    elif t == "work" and link.get("kind") in _WORK_MODEL and link.get("id"):
        obj = db.get(_WORK_MODEL[link["kind"]], link["id"])
        pid = getattr(obj, "project_id", None) if obj else None
    elif t == "project" and link.get("project_id"):
        obj = db.get(Project, link["project_id"])
        pid = obj.id if obj else None
    elif t == "report" and link.get("report_id"):
        obj = db.get(Report, link["report_id"])
        pid = obj.project_id if obj else None
    else:
        cache[key] = (NOLINK, None)
        return cache[key]
    cache[key] = (FOUND if obj is not None else GONE, pid)
    return cache[key]


def provenance(db: Session, m: ChatMessage, cache: dict | None = None) -> Provenance:
    if m.role != "assistant" or m.status != "DONE":
        return Provenance(set(), True)  # a question, or an answer in progress / failed
    if m.mode == "RULE":  # a fixed reply uses no record, but "확인 불가: <프로젝트> · 이번 주에서 …" may name the projects of its scope
        scope = m.scope or {}
        return Provenance({p["id"] for p in scope.get("projects", []) if p.get("id")} if scope.get("how") in NAMED_SCOPES else set(), True)
    if m.sources is None and m.scope is None:
        return Provenance(set(), False)
    cache = {} if cache is None else cache
    out: set[str] = set()
    for s in m.sources or []:
        state, now = _current_project(db, s.get("link") or {}, cache)
        if state == FOUND:
            if now:
                out.add(now)
            elif s.get("project_id"):
                out.add(s["project_id"])  # the record left every project: judged by where it came from
        elif s.get("project_id"):
            out.add(s["project_id"])  # deleted record (GONE) or no link: the project stored with it
    scope = m.scope or {}
    if scope.get("how") in NAMED_SCOPES:
        out |= {p["id"] for p in scope.get("projects", []) if p.get("id")}
    return Provenance(out, True)


def shown_sources(db: Session, sources: list[dict] | None, cache: dict | None = None) -> list[dict] | None:
    """Sources as displayed: a record deleted since the answer keeps its text (it was visible then) but loses its link."""
    if not sources:
        return sources
    cache = {} if cache is None else cache
    out = []
    for s in sources:
        state, _ = _current_project(db, s.get("link") or {}, cache)
        out.append(s | {"link": {}, "gone": True} if state == GONE else s)
    return out


def _ok(projects: set[str], allowed: set[str] | None) -> bool:
    return allowed is None or projects <= allowed


@dataclass
class Shown:
    message: ChatMessage
    withheld: str | None
    unknown: bool


def present(db: Session, user: User | None, s: ChatSession, messages: list[ChatMessage]) -> list[Shown]:
    """Each message with what the user may see of it now (project.view)."""
    visible = access.visible_project_ids(db, user)
    cache: dict = {}
    out = []
    for m in messages:
        p = provenance(db, m, cache)
        withheld = None
        if p.known and not _ok(p.projects, visible):
            withheld = WITHHELD
        elif not p.known and s.project_id and not _ok({s.project_id}, visible):
            withheld = WITHHELD
        out.append(Shown(m, withheld, not p.known))
    return out


def usable(db: Session, user: User | None, s: ChatSession, m: ChatMessage, allowed: set[str] | None, cache: dict | None = None) -> bool:
    """May this answer go back to the LLM as conversation history now (ai.context, the session's project)?"""
    p = provenance(db, m, cache)
    if not p.known:
        return False
    if not _ok(p.projects, allowed):
        return False
    return not s.project_id or p.projects <= {s.project_id}


def visible_scope(scope: dict | None, visible: set[str] | None) -> dict | None:
    """The scope without the projects the user no longer sees (their names are not shown)."""
    if not scope or visible is None:
        return scope
    return scope | {"projects": [p for p in scope.get("projects", []) if p.get("id") in visible]}


def session_project_hidden(db: Session, user: User | None, s: ChatSession) -> bool:
    if not s.project_id:
        return False
    visible = access.visible_project_ids(db, user)
    return visible is not None and s.project_id not in visible


def hidden_sessions(db: Session, user: User | None, sessions: list[ChatSession]) -> set[str]:
    visible = access.visible_project_ids(db, user)
    if visible is None:
        return set()
    return {x.id for x in sessions if x.project_id and x.project_id not in visible}

