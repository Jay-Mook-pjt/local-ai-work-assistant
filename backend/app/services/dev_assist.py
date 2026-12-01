"""Role-based workspace PHASE 6: AI development support (docs/role-workspace/PHASE0-analysis.md §9, §11 PHASE 6).

Five tools, all answered by the existing local LLM (qwen3:14b, decision D6: no code model added) through the chat
pipeline (one answer at a time, kept as a conversation of the user, context_type "DEV"):

* CODE_DRAFT   코드 초안          — a draft for a request, following the project's technical environment
* CODE_REVIEW  코드 검토          — review notes on pasted code
* ERROR_LOG    오류 로그 분석      — likely causes and checks for a pasted log
* TEST_CASES   테스트 케이스 초안   — test cases for a request / work item
* SIMILAR      유사 장애 찾기      — search only, NO LLM: resolved defects and incident documents of the project

Context, in this order: the technical environment, the linked work item (and its confirmed links, PHASE 5), then the
project's documents found for the request (verified knowledge first) and, for logs, similar resolved defects.
Records are cited [S#]; the code / analysis is a suggestion shown apart ("AI 제안"). Nothing is executed, nothing is
written to a repository, setting or record. Obvious secrets in the pasted material are masked before it is stored.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import access
from app.models import Defect, Project, ProjectTechEnv, User
from app.services import tech_env
from app.services.si import quality

MODES = {"CODE_DRAFT": "코드 초안", "CODE_REVIEW": "코드 검토", "ERROR_LOG": "오류 로그 분석", "TEST_CASES": "테스트 케이스 초안", "SIMILAR": "유사 장애 찾기"}
NEEDS_MATERIAL = {"CODE_REVIEW", "ERROR_LOG"}
REQUEST_MAX, MATERIAL_MAX = 2000, 12000
RECORD_CHARS = 6000
DOC_HITS, DEFECT_HITS = 6, 6
VERIFIED_BOOST = 1.5

# a name that contains a secret word (DB_PASSWORD, jwtSecret, x-api-key …), then = : or a space, then the value
_SECRET = re.compile(r"(?i)\b([\w.-]*?(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|authorization)[\w.-]*)"
                     r"([\"'\]]*\s*[:=]\s*|\s+)(\"[^\"]*\"|'[^']*'|`[^`]*`|bearer\s+\S+|[^\s,;)]+)")
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)


class DevError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def redact(text: str) -> tuple[str, int]:
    """Masks values that look like passwords, tokens, keys. Returns the text and how many were masked."""
    n = 0

    def sub(m: re.Match) -> str:
        nonlocal n
        n += 1
        return f"{m.group(1)}{m.group(2)}***"

    text, k = _PEM.subn("-----PRIVATE KEY (가림)-----", text or "")
    n += k
    return _SECRET.sub(sub, text), n


def compose(mode: str, request: str, material: str) -> str:
    """The user's message as stored (and shown): request, then the pasted material in a fenced block."""
    out = request.strip()
    if material.strip():
        out += f"\n\n```\n{material.strip()}\n```"
    return out


def split(content: str) -> tuple[str, str]:
    m = re.search(r"\n\n```\n(.*)\n```\s*$", content, re.S)
    return (content[: m.start()].strip(), m.group(1)) if m else (content.strip(), "")


class DevAnswer(BaseModel):
    answer: str = Field(description="기록(기술 환경·업무·문서·결함)으로 확인되는 사실만, 문장마다 [S#] 근거. 없으면 빈 문자열")
    general_knowledge: str = Field(default="", description="AI 제안(기록 아님): 코드 초안·검토 의견·원인 후보·확인 순서·테스트 케이스. 요청한 결과물을 반드시 여기에 작성")
    insufficient: bool = Field(default=False, description="기록이 부족하면 true")


@dataclass
class Ask:
    mode: str
    request: str
    material: str
    work: dict | None  # {"kind", "id"} — a work item of the same project


# ---- records ------------------------------------------------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9_.]{2,}|[가-힣]{2,}|\d{3,}", text or "")]


def _defect_hits(db: Session, pr: Project, words: list[str], limit: int, Source) -> list:
    """Defects of the project sharing words with the request / log; solved ones (with a resolution) first."""
    if not words:
        return []
    want = set(words)
    scored = []
    for d in db.scalars(select(Defect).where(Defect.project_id == pr.id, Defect.deleted_at.is_(None))):
        body = f"{d.title} {d.description} {d.steps_to_reproduce or ''} {d.resolution or ''}".lower()
        hit = sorted(w for w in want if w in body)
        if not hit:
            continue
        solved = bool(d.resolution) or d.status in ("RESOLVED", "VERIFIED", "CLOSED")
        scored.append((len(hit) + (1.0 if solved else 0.0), d, hit, solved))
    scored.sort(key=lambda x: (-x[0], x[1].df_no))
    out = []
    for score, d, hit, solved in scored[:limit]:
        text = f"{quality.DEFECT_LABEL.get(d.status, d.status)} · {d.description}" + (f" · 조치: {d.resolution}" if d.resolution else "")
        src = Source("DEFECT", pr.id, pr.name, f"결함 {d.df_code} {d.title}" + (" (해결됨)" if solved else ""), " ".join(text.split())[:420], None,
                     {"type": "work", "kind": "DEFECT", "id": d.id})
        src.rank = len(out)
        out.append((score, src, hit))
    return out


def _doc_hits(db: Session, pr: Project, query: str, limit: int, Source, *, incidents_first: bool = False) -> list:
    from app.services.knowledge import search as ksearch  # noqa: PLC0415
    from app.services.knowledge.index import CATEGORIES  # noqa: PLC0415

    res = ksearch.search(db, pr.id, query[:300], kinds={"DOCUMENT"}, limit=limit * 3, use_semantic=False)
    ranked = []
    for h in res.documents:
        boost = VERIFIED_BOOST if h.document.verified_at else 1.0
        if incidents_first and h.document.category == "INCIDENT":
            boost *= 1.3
        ranked.append((h.score * boost, h))
    ranked.sort(key=lambda x: -x[0])
    out, per_doc = [], {}
    for score, h in ranked:
        if per_doc.get(h.document.id, 0) >= 2:
            continue
        per_doc[h.document.id] = per_doc.get(h.document.id, 0) + 1
        tag = " · 검증된 지식" if h.document.verified_at else ""
        kind = CATEGORIES.get(h.document.category or "", "문서")
        src = Source("DOCUMENT", pr.id, pr.name, f"{kind}{tag}: {h.document.title} ({ksearch.location_label(h.chunk.location)})", " ".join(h.chunk.text.split())[:420],
                     None, {"type": "document", "document_id": h.document.id, "chunk_id": h.chunk.id})
        src.rank = len(out)
        out.append((score, src, h.matched))
        if len(out) >= limit:
            break
    return out


def gather(db: Session, user: User, pr: Project, ask: Ask) -> tuple[list, list[str]]:
    """Sources in order (tech env, work item + links, documents, defects) and notes."""
    from app.services import work_detail  # noqa: PLC0415
    from app.services.chat.retrieval import Source  # noqa: PLC0415

    notes: list[str] = []
    sources: list = []
    env = db.get(ProjectTechEnv, pr.id)
    if not tech_env.is_empty(env):
        sources.append(Source("TECH_ENV", pr.id, pr.name, "프로젝트 기술 환경", tech_env.as_text(env), None, {"type": "project", "project_id": pr.id, "tab": "overview"}))
    elif ask.mode != "SIMILAR":
        notes.append("이 프로젝트에 기술 환경이 등록되지 않아 일반적인 기준으로 답했습니다. PM · PL이 개발 지원 화면에서 등록할 수 있습니다.")
    if ask.work:
        ctx = work_detail.context(db, user, ask.work["kind"], ask.work["id"], access.ai_project_ids(db, user))
        if ctx is None or ctx.project.id != pr.id:
            notes.append("연결한 업무를 볼 수 없거나 다른 프로젝트의 업무여서 업무 문맥 없이 답했습니다.")
        else:
            sources += ctx.sources[:8]
    query = f"{ask.request} {ask.material[:600]}"
    if ask.mode in ("ERROR_LOG", "SIMILAR"):
        for _, src, _ in _defect_hits(db, pr, _words(query), DEFECT_HITS, Source):
            sources.append(src)
    for _, src, _ in _doc_hits(db, pr, query, DOC_HITS, Source, incidents_first=ask.mode in ("ERROR_LOG", "SIMILAR")):
        sources.append(src)
    seen, uniq = set(), []
    for s in sources:
        key = (s.kind, str(s.link))
        if key not in seen:
            seen.add(key)
            uniq.append(s)
    for i, s in enumerate(uniq, start=1):
        s.ref = f"S{i}"
    return uniq, notes


# ---- answering ------------------------------------------------------------------------------------------------------------------

INSTRUCTION = {
    "CODE_DRAFT": "요청한 기능의 코드 초안을 general_knowledge에 씁니다. 기술 환경(언어·프레임워크·허용 라이브러리·코딩 규칙)을 따르고, "
                  "허용 라이브러리에 없는 라이브러리가 필요하면 그 이유를 적고 '도입 승인 필요'라고 표시합니다. 코드는 ``` 블록으로 씁니다.",
    "CODE_REVIEW": "<material>의 코드를 검토합니다. general_knowledge에 문제점을 심각한 것부터 목록으로 쓰고(줄 또는 함수 이름, 이유, 고칠 방법), "
                   "기술 환경의 코딩 규칙과 다른 점도 적습니다. 코드를 실행했다고 말하지 않습니다.",
    "ERROR_LOG": "<material>의 오류 로그를 분석합니다. general_knowledge에 가능성이 높은 원인 후보와 확인 순서를 목록으로 씁니다. "
                 "기록에 비슷한 결함·장애 사례가 있으면 answer에 근거 번호와 함께 그 조치 내용을 적습니다.",
    "TEST_CASES": "요청(또는 연결한 업무)을 검증할 테스트 케이스 초안을 general_knowledge에 표로 씁니다: 번호 | 목적 | 사전 조건 | 절차 | 기대 결과. "
                  "정상·경계·예외·오류 경우를 포함합니다.",
}


def _block(sources: list) -> str:
    from app.agents.project_memory_agent import sanitize  # noqa: PLC0415

    lines, used = [], 0
    for s in sources:
        line = f"[{s.ref}] {sanitize(s.title, 160)} | {sanitize(s.text, 440)}"
        if used + len(line) > RECORD_CHARS:
            break
        lines.append(line)
        used += len(line)
    return "<work_records>\n" + "\n".join(lines) + "\n</work_records>"


def _material(text: str) -> str:
    """Pasted code / log as data: keeps its lines, but nothing in it can close the block or look like our markup."""
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text or "")
    return t.replace("<", "‹").replace(">", "›")[:MATERIAL_MAX]


def prompt(pr: Project, ask: Ask, sources: list, role_label: str | None) -> str:
    from app.agents.project_memory_agent import sanitize  # noqa: PLC0415

    return (
        f"프로젝트: {sanitize(pr.name, 80)}\n도구: {MODES[ask.mode]}\n질문자 역할: {role_label or '확인 안 됨'}\n"
        f"지시: {INSTRUCTION[ask.mode]}\n"
        + _block(sources)
        + (f"\n<material>\n{_material(ask.material)}\n</material>" if ask.material.strip() else "")
        + f"\n\n요청: {sanitize(ask.request, REQUEST_MAX)}"
    )


def records_only(sources: list) -> str:
    return "\n".join(f"- {s.title}: {s.text} [{s.ref}]" for s in sources)


def answer(db: Session, user: User, pr: Project, ask: Ask, *, chat=None, progress=None):
    """Returns an orchestrator Reply (mode AI | RECORDS | RULE)."""
    from app.agents import chat_orchestrator as orch  # noqa: PLC0415
    from app.ai import registry  # noqa: PLC0415
    from app.services import llm_service, prompt_service, settings_service  # noqa: PLC0415
    from app.services.chat import verify  # noqa: PLC0415

    scope = {"how": "SESSION", "projects": [{"id": pr.id, "name": pr.name, "code": pr.project_code}], "dev": {"mode": ask.mode, "label": MODES[ask.mode]}}
    sources, notes = gather(db, user, pr, ask)
    src_dicts = [s.as_dict() for s in sources]
    if ask.mode == "SIMILAR":
        found = [s for s in sources if s.kind in ("DEFECT", "DOCUMENT")]
        if not found:
            return orch.Reply("확인 불가: 이 프로젝트의 결함과 문서에서 비슷한 장애 기록을 찾지 못했습니다. 오류 메시지의 핵심 단어나 화면 이름으로 다시 찾아 보세요.",
                              "RULE", ask.mode, scope, src_dicts, insufficient=True, notes=notes)
        for d in src_dicts:
            d["cited"] = d["kind"] in ("DEFECT", "DOCUMENT")
        return orch.Reply("비슷한 기록입니다(단어가 겹치는 순서, 해결된 결함과 검증된 지식 우선). AI 요약 없이 기록을 그대로 보여 드립니다.\n"
                          + records_only(found), "RECORDS", ask.mode, scope, src_dicts, notes=notes)
    if orch.meeting_job_running(db):
        notes.append("회의 분석이 진행 중이어서 AI 없이 찾은 기록만 보여 드립니다(AI 작업은 한 번에 하나씩 실행합니다).")
        return orch.Reply(records_only(sources) or "관련 기록이 없습니다.", "RECORDS", ask.mode, scope, src_dicts, notes=notes)

    role = access.project_role(db, user, pr.id)
    role_label = access.ROLE_LABEL.get(role) if role else ("관리자" if access.is_admin(user) else None)
    model, _ = settings_service.llm_model(db)
    call = chat or registry.llm().chat_json
    if progress:  # conversational assistant PHASE 2
        progress("GENERATE")
    t0 = time.perf_counter()
    try:
        result, _stats = call(system=prompt_service.render("dev_assist"), user=prompt(pr, ask, sources, role_label), schema=DevAnswer, model=model, purpose="chat")
    except llm_service.LLMError as exc:
        notes.append(f"AI 답변을 만들지 못해 찾은 기록만 보여 드립니다: {exc}")
        return orch.Reply(records_only(sources) or "관련 기록이 없습니다.", "RECORDS", ask.mode, scope, src_dicts, notes=notes)
    seconds = round(time.perf_counter() - t0, 1)
    if progress:
        progress("VERIFY")
    refs = {s.ref for s in sources}
    checked = verify.check(result.answer or "", refs, {s.ref: s.text for s in sources})
    notes += checked.notes
    general = (result.general_knowledge or "").strip() or None
    content = checked.text.strip()
    insufficient = bool(result.insufficient)
    # records the suggestion itself refers to ([S1] = the tech env, …) count as used, so the source list shows them
    in_general = [f"S{n}" for n in dict.fromkeys(verify.REF.findall(general or "")) if f"S{n}" in refs]
    if not content:
        if general and in_general:
            content = f"아래 AI 제안은 {' '.join(f'[{r}]' for r in in_general)} 기록을 참고했습니다. 제안 자체는 기록이 아니므로 검토 후 사용하세요."
        elif general:
            content = "기록으로 바로 확인되는 내용은 없습니다. 아래 AI 제안은 기록이 아니므로 검토 후 사용하세요."
        else:
            content = "확인 불가: 답을 만들지 못했습니다."
        insufficient = insufficient or not general
    used = set(checked.used) | set(in_general)
    for d in src_dicts:
        d["cited"] = d["ref"] in used
    return orch.Reply(content, "AI", ask.mode, scope, src_dicts, general, insufficient, notes, model, seconds)
