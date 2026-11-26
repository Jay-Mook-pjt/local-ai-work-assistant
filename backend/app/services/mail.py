"""Email agent (PHASE I): contacts, report / project-status mail, attachments, approved sending.

Same approval rule as the meeting mail (app.services.email_service): preview returns exactly what would
be sent plus a hash of it; send needs confirm=True and the same hash, recomputed from the current data
(recipients, subject, body, every attachment's content). Nothing the user did not see can go out, and
the AI never calls send. SMTP settings and passwords stay in .env / macOS Keychain (email_service).
"""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
import re
import smtplib
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Contact, KnowledgeDocument, Meeting, OutboundEmail, Project, Report
from app.services import email_service, storage
from app.services.email_service import EmailError, clean_addresses
from app.services.report import export as rexport, service as rservice
from app.services.task import queries

log = logging.getLogger(__name__)
REF_MARKS = re.compile(r"\s*\[S\d+\]|\s*\(근거 없음\)")
KINDS = ("REPORT", "PROJECT_STATUS")


# ---- contacts ----------------------------------------------------------------------------------


def _contact_fields(name: str, email: str, organization: str | None, memo: str | None, project_id: str | None, db: Session) -> dict:
    n = (name or "").strip()
    if not n or "\n" in n or "\r" in n:
        raise EmailError("이름을 한 줄로 입력하세요.", 422)
    addr = clean_addresses([email], "이메일")
    if not addr:
        raise EmailError("이메일 주소를 입력하세요.", 422)
    if project_id and db.get(Project, project_id) is None:
        raise EmailError("프로젝트를 찾을 수 없습니다.", 404)
    return {"name": n[:100], "email": addr[0].lower(), "organization": (organization or "").strip()[:200] or None, "memo": (memo or "").strip()[:2000] or None,
            "project_id": project_id or None}


def create_contact(db: Session, **kw) -> Contact:
    f = _contact_fields(db=db, **kw)
    if db.scalar(select(Contact.id).where(Contact.email == f["email"])):
        raise EmailError("이미 등록된 이메일 주소입니다.", 409)
    c = Contact(**f)
    db.add(c)
    db.commit()
    return c


def update_contact(db: Session, c: Contact, **kw) -> Contact:
    f = _contact_fields(db=db, **kw)
    if f["email"] != c.email and db.scalar(select(Contact.id).where(Contact.email == f["email"])):
        raise EmailError("이미 등록된 이메일 주소입니다.", 409)
    for k, v in f.items():
        setattr(c, k, v)
    db.commit()
    return c


def list_contacts(db: Session, q: str | None = None, project: str | None = None) -> list[Contact]:
    stmt = select(Contact).order_by(Contact.name)
    if project:
        stmt = stmt.where(Contact.project_id == project)
    if q and q.strip():
        like = "%" + q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(func.lower(Contact.name).like(like, escape="\\") | Contact.email.like(like, escape="\\")
                          | func.lower(func.coalesce(Contact.organization, "")).like(like, escape="\\"))
    return list(db.scalars(stmt.limit(1000)))


# ---- sources --------------------------------------------------------------------------------------


@dataclass
class Source:
    kind: str
    report: Report | None = None
    project: Project | None = None


def load_source(db: Session, kind: str, report_id: str | None, project_id: str | None) -> Source:
    if kind == "REPORT":
        r = db.get(Report, report_id) if report_id else None
        if r is None:
            raise EmailError("보고서를 찾을 수 없습니다.", 404)
        if r.status != "FINAL":
            raise EmailError("확정된 보고서만 메일로 보낼 수 있습니다. 보고서를 검토하고 확정한 뒤 보내세요.", 409)
        return Source(kind, report=r, project=db.get(Project, r.project_id) if r.project_id else None)
    if kind == "PROJECT_STATUS":
        p = db.get(Project, project_id) if project_id else None
        if p is None:
            raise EmailError("프로젝트를 찾을 수 없습니다.", 404)
        return Source(kind, project=p)
    raise EmailError("알 수 없는 메일 종류입니다.", 422)


def _strip_refs(text: str) -> str:
    return REF_MARKS.sub("", text)


def report_draft(db: Session, r: Report) -> tuple[str, str]:
    v = rservice.version(db, r)
    if v is None:
        raise EmailError("보고서 내용이 없습니다.", 409)
    period = f" ({r.period_start} ~ {r.period_end})" if r.period_start or r.period_end else ""
    lines = ["안녕하세요.", "", f"‘{r.title}’ 보고서를 공유드립니다{period}.", ""]
    for s in v.content.get("sections", []):
        lines.append(f"■ {s['title']}")
        lines += [_strip_refs(ln) for ln in s["body"].splitlines() if ln.strip()]
        lines.append("")
    lines += ["업무·이슈 표와 근거 자료는 첨부한 보고서 파일에 있습니다.", "", "감사합니다."]
    return f"[{rexport.KINDS[r.kind].label}] {r.title}", "\n".join(lines)


def project_status_draft(db: Session, p: Project, today: date | None = None) -> tuple[str, str]:
    """Built from the DB as it is now — no AI: counts, statuses and dates are exact."""
    today = today or date.today()
    tasks = queries.list_tasks(db, project=p.id, status="OPEN", today=today)
    overdue = [t for t in tasks if t.is_overdue]
    meetings = list(db.scalars(select(Meeting).where(Meeting.project_id == p.id, Meeting.meeting_date <= today).order_by(Meeting.meeting_date.desc()).limit(3)))
    decisions = [d for d in queries.list_decisions(db, project=p.id) if d.status in ("ACTIVE", "RECORDED")][:5]
    issues = [i for i in queries.list_issues(db, project=p.id) if i.status not in ("RESOLVED", "CLOSED")][:5]
    status_ko = {"TODO": "대기", "IN_PROGRESS": "진행 중", "BLOCKED": "보류"}
    lines = ["안녕하세요.", "", f"{p.name} 프로젝트 진행 현황을 공유드립니다({today.isoformat()} 기준).", ""]
    lines.append("■ 최근 회의")
    lines += [f"- {m.meeting_date.isoformat()} {m.title}" for m in meetings] or ["- 없음"]
    lines += ["", f"■ 진행 중 업무 {len(tasks)}건" + (f" (지연 {len(overdue)}건)" if overdue else "")]
    for t in tasks[:12]:
        due = t.due_date.isoformat() if t.due_date else (t.deadline if t.deadline and t.deadline != "미확인" else "미정")
        lines.append(f"- {t.task} — 담당 {t.assignee} / {status_ko.get(t.display_status, t.display_status)}{' (지연)' if t.is_overdue else ''} / 기한 {due}")
    if len(tasks) > 12:
        lines.append(f"- 외 {len(tasks) - 12}건")
    lines += ["", "■ 주요 결정사항"] + ([f"- {d.content}" + (f" ({d.meeting_date.isoformat()})" if d.meeting_date else "") for d in decisions] or ["- 없음"])
    lines += ["", "■ 미결 이슈"] + ([f"- {i.content}" for i in issues] or ["- 없음"])
    lines += ["", "감사합니다."]
    return f"[진행 현황] {p.name} ({today.isoformat()})", "\n".join(lines)


def draft(db: Session, src: Source) -> tuple[str, str]:
    return report_draft(db, src.report) if src.kind == "REPORT" else project_status_draft(db, src.project)


# ---- attachments ---------------------------------------------------------------------------------


@dataclass
class Attachment:
    key: str  # report:<id>:docx | report:<id>:pdf | document:<id>
    name: str
    size: int | None  # None = generated when sent
    fingerprint: str  # what the hash covers (report version + status, or the file's sha256)
    label: str


def available_attachments(db: Session, src: Source) -> list[Attachment]:
    out: list[Attachment] = []
    reports = [src.report] if src.kind == "REPORT" else list(db.scalars(select(Report).where(Report.project_id == src.project.id, Report.status == "FINAL")
                                                                         .order_by(Report.finalized_at.desc()).limit(5)))
    for r in reports:
        v = rservice.version(db, r)
        if v is None:
            continue
        for fmt in ("pdf", "docx"):
            out.append(Attachment(f"report:{r.id}:{fmt}", rexport.filename(r, v, fmt), None, f"{r.id}:v{v.version}:{r.status}", f"보고서 {fmt.upper()} — {r.title} (v{v.version})"))
    if src.project is not None:
        for d in db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.project_id == src.project.id).order_by(KnowledgeDocument.uploaded_at.desc()).limit(50)):
            out.append(Attachment(f"document:{d.id}", d.original_filename, d.size_bytes, d.sha256, f"업무 문서 — {d.title}"))
    return out


def _resolve(db: Session, src: Source, keys: list[str]) -> list[Attachment]:
    avail = {a.key: a for a in available_attachments(db, src)}
    chosen = []
    for k in dict.fromkeys(keys):  # keep order, drop duplicates
        if k not in avail:
            raise EmailError("선택한 첨부파일을 찾을 수 없습니다. 다시 미리보기를 확인하세요.", 409)
        chosen.append(avail[k])
    return chosen


def _bytes(db: Session, a: Attachment) -> tuple[str, bytes, str]:
    if a.key.startswith("report:"):
        _, rid, fmt = a.key.split(":")
        r = db.get(Report, rid)
        v = rservice.version(db, r)
        data = rexport.to_pdf(r, v) if fmt == "pdf" else rexport.to_docx(r, v)
        mime = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return a.name, data, mime
    d = db.get(KnowledgeDocument, a.key.split(":", 1)[1])
    data = storage.resolve(d.stored_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != d.sha256:
        raise EmailError(f"첨부파일 ‘{d.original_filename}’이 등록 후 바뀌었습니다. 보내지 않았습니다.", 409)
    return d.original_filename, data, d.mime_type.split(";")[0] or (mimetypes.guess_type(d.original_filename)[0] or "application/octet-stream")


# ---- prepare / send ------------------------------------------------------------------------------------


@dataclass
class Prepared:
    src: Source
    to: list[str]
    cc: list[str]
    subject: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    content_hash: str = ""
    warnings: list[str] = field(default_factory=list)


def prepare(db: Session, kind: str, report_id: str | None, project_id: str | None, to: list[str], cc: list[str], subject: str | None, body: str | None,
            attachments: list[str]) -> Prepared:
    s = get_settings()
    src = load_source(db, kind, report_id, project_id)
    to_ = clean_addresses(to, "받는 사람")
    cc_ = [a for a in clean_addresses(cc, "참조") if a.lower() not in (t.lower() for t in to_)]
    if not to_:
        raise EmailError("받는 사람을 1명 이상 입력하세요.", 422)
    if len(to_) + len(cc_) > s.email_max_recipients:
        raise EmailError(f"수신자는 최대 {s.email_max_recipients}명까지 가능합니다.", 422)
    d_subject, d_body = (None, None) if subject is not None and body is not None else draft(db, src)
    subject = (subject if subject is not None else d_subject).strip()
    body = (body if body is not None else d_body).replace("\r\n", "\n").strip()
    if not subject or "\r" in subject or "\n" in subject:
        raise EmailError("제목은 한 줄로 입력하세요.", 422)
    if not body:
        raise EmailError("본문을 입력하세요.", 422)
    files = _resolve(db, src, attachments)
    known = sum(a.size or 0 for a in files)
    if known > s.email_max_attachment_mb * 1024 * 1024:
        raise EmailError(f"첨부파일이 모두 {s.email_max_attachment_mb}MB를 넘습니다. 일부를 빼세요.", 422)
    warnings = []
    known_emails = {c for (c,) in db.execute(select(Contact.email))}
    unknown = [a for a in to_ + cc_ if a.lower() not in known_emails]
    if unknown:
        warnings.append(f"연락처에 없는 주소가 있습니다: {', '.join(unknown)} — 주소를 다시 확인하세요.")
    if "(근거 없음)" in body or re.search(r"\[S\d+\]", body):
        warnings.append("본문에 근거 표시([S#] 또는 ‘근거 없음’)가 남아 있습니다. 받는 사람에게 그대로 보입니다.")
    payload = {"kind": kind, "report": report_id, "project": project_id, "to": to_, "cc": cc_, "subject": subject, "body": body,
               "files": [[a.key, a.fingerprint] for a in files]}
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return Prepared(src, to_, cc_, subject, body, files, digest, warnings)


def send(db: Session, p: Prepared, by: str) -> OutboundEmail:
    problem = email_service.config_problem()
    if problem:
        raise EmailError(problem, 409)
    s = get_settings()
    files = [_bytes(db, a) for a in p.attachments]
    if sum(len(b) for _, b, _ in files) > s.email_max_attachment_mb * 1024 * 1024:
        raise EmailError(f"첨부파일이 모두 {s.email_max_attachment_mb}MB를 넘습니다. 일부를 빼세요.", 422)
    msg = email_service.build_message(email_service.Prepared(p.to, p.cc, p.subject, p.body, False, None, p.content_hash, ""), None)
    for name, data, mime in files:
        main, _, sub = mime.partition("/")
        msg.add_attachment(data, maintype=main or "application", subtype=sub or "octet-stream", filename=name)
    rec = OutboundEmail(kind=p.src.kind, project_id=p.src.project.id if p.src.project else None, report_id=p.src.report.id if p.src.report else None,
                        report_version=p.src.report.current_version if p.src.report else None, to=p.to, cc=p.cc, subject=p.subject, body=p.body,
                        attachments=[{"key": a.key, "name": n, "size": len(b)} for a, (n, b, _) in zip(p.attachments, files, strict=True)],
                        status="FAILED", sent_by=by)
    db.add(rec)
    try:
        server = email_service._connect()  # noqa: SLF001 - same SMTP login as the meeting mail
        try:
            refused = server.send_message(msg)
        finally:
            try:
                server.quit()
            except smtplib.SMTPException:
                pass
        if refused:
            rec.error = "일부 수신자가 거부되었습니다: " + ", ".join(refused)
        rec.status = "SENT"
    except EmailError as exc:
        rec.error = str(exc)
        db.commit()
        raise
    except (smtplib.SMTPException, OSError) as exc:
        rec.error = f"발송 실패: {type(exc).__name__}: {exc}"[:1000]
        db.commit()
        raise EmailError(rec.error, 502) from exc
    db.commit()
    log.info("%s mail sent to %d recipient(s), %d attachment(s)", p.src.kind, len(p.to) + len(p.cc), len(files))
    return rec


# ---- AI summary (optional; the user reviews it in the compose box before any preview) -------------


_BOILERPLATE = re.compile(r"^(안녕하세요|감사합니다)|공유드립니다|첨부한|해당 기간 기록 없음|^- 없음$|^- \(AI 초안 없음")


def summary_source(text: str) -> list[str]:
    """Only the substance of a draft: no greeting, sign-off, 'sharing' sentence or empty placeholders."""
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not _BOILERPLATE.search(ln.strip())]


def ai_summary(db: Session, src: Source, chat=None) -> tuple[str, list[str]]:
    """A 2–4 sentence opening summary written from the mail's own draft text. Dates not found in that
    text are reported. Refused while a meeting is being analysed (one heavy AI task at a time)."""
    from pydantic import BaseModel, Field  # noqa: PLC0415

    from app.agents.chat_orchestrator import meeting_job_running  # noqa: PLC0415
    from app.agents.project_memory_agent import sanitize  # noqa: PLC0415
    from app.ai import registry  # noqa: PLC0415
    from app.services import llm_service, prompt_service, settings_service  # noqa: PLC0415
    from app.services.chat import verify  # noqa: PLC0415

    class Summary(BaseModel):
        summary: str = Field(description="메일 첫머리 요약 2~4문장")

    if meeting_job_running(db):
        raise EmailError("회의 분석이 진행 중입니다. 끝난 뒤 다시 시도하세요(AI 작업은 한 번에 하나씩 실행합니다).", 409)
    _, source = draft(db, src)
    body = "\n".join(sanitize(ln, 400) for ln in summary_source(source))
    model, _ = settings_service.llm_model(db)
    call = chat or registry.llm().chat_json
    try:
        r, _ = call(system=prompt_service.render("email_summary"), user=f"<mail_source>\n{body}\n</mail_source>\n\n위 내용을 요약하세요.", schema=Summary,
                    model=model, purpose="email_summary")
    except llm_service.LLMError as exc:
        raise EmailError(f"AI 요약을 만들지 못했습니다: {exc}", 503) from exc
    text = re.sub(r"\s+", " ", r.summary).strip()
    pool = verify.dates_in(source)
    notes = []
    unknown = [f"{m}월 {d}일" if y is None else f"{y}-{m:02d}-{d:02d}" for (y, m, d) in verify.dates_in(text) if not verify._known((y, m, d), pool)]  # noqa: SLF001
    if unknown:
        notes.append(f"요약에 원문에 없는 날짜가 있습니다: {', '.join(sorted(set(unknown)))} — 고치거나 지우세요.")
    return text, notes
