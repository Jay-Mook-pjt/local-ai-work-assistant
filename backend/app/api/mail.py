"""Email agent API (PHASE I): contacts, report / project-status mail (preview → approved send), history."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import DB
from app.config import get_settings
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import Contact, EmailHistory, Meeting, OutboundEmail, Project, Report
from app.services import email_service, mail
from app.services.email_service import EmailError

router = APIRouter(prefix="/api", tags=["mail"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
OptId = Field(default=None, pattern=r"^[0-9a-f]{32}$")


def _raise(exc: EmailError) -> None:
    raise HTTPException(exc.status_code, str(exc)) from exc


# ---- contacts ----------------------------------------------------------------------------------


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    organization: str | None = Field(default=None, max_length=200)
    memo: str | None = Field(default=None, max_length=2000)
    project_id: str | None = OptId


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    organization: str | None
    memo: str | None
    project_id: str | None
    project_name: str | None = None
    updated_at: datetime


def _contacts_out(db: DB, rows: list[Contact]) -> list[ContactOut]:
    pids = {c.project_id for c in rows if c.project_id}
    names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    out = []
    for c in rows:
        o = ContactOut.model_validate(c)
        o.project_name = names.get(c.project_id)
        out.append(o)
    return out


@router.get("/contacts", response_model=list[ContactOut])
@access.policy("login")
def list_contacts(db: DB, request: Request, q: Annotated[str | None, Query(max_length=100)] = None,
                  project: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> list[ContactOut]:
    vis = access.Visible(db, current_user(request))  # SI-K: contacts of the user's projects + their own without a project
    return _contacts_out(db, [c for c in mail.list_contacts(db, q, project) if vis.project_ok(c.project_id, c.created_by)])


@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
@access.policy("contact.manage")
def create_contact(body: ContactIn, db: DB, request: Request) -> ContactOut:
    if body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "contact.manage", body.project_id)
    try:
        c = mail.create_contact(db, **body.model_dump())
    except EmailError as exc:
        _raise(exc)
    c.created_by = actor(request)
    db.commit()
    audit_request(db, request, "CONTACT_CREATE", target_type="contact", target_id=c.id, detail={"email": c.email})
    return _contacts_out(db, [c])[0]


def _contact(db: DB, contact_id: str, request: Request) -> Contact:
    """SI-K: contact.manage in the contact's project; a contact without a project: whoever added it (and ADMIN)."""
    c = db.get(Contact, contact_id)
    if c is None:
        raise HTTPException(404, "연락처를 찾을 수 없습니다.")
    access.require_on(db, request, "contact.manage", c.project_id, c.created_by, not_found="연락처를 찾을 수 없습니다.", target=("contact", c.id))
    return c


@router.put("/contacts/{contact_id}", response_model=ContactOut)
@access.policy("contact.manage")
def update_contact(contact_id: Id, body: ContactIn, db: DB, request: Request) -> ContactOut:
    c = _contact(db, contact_id, request)
    if body.project_id and body.project_id != c.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "contact.manage", body.project_id)
    try:
        mail.update_contact(db, c, **body.model_dump())
    except EmailError as exc:
        db.rollback()
        _raise(exc)
    audit_request(db, request, "CONTACT_UPDATE", target_type="contact", target_id=c.id, detail={"email": c.email})
    return _contacts_out(db, [c])[0]


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("contact.manage")
def delete_contact(contact_id: Id, db: DB, request: Request) -> Response:
    c = _contact(db, contact_id, request)
    detail = {"email": c.email, "name": c.name}
    db.delete(c)
    db.commit()
    audit_request(db, request, "DELETE", target_type="contact", target_id=contact_id, detail=detail)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- report / project-status mail ---------------------------------------------------------------------


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["REPORT", "PROJECT_STATUS"]
    report_id: str | None = OptId
    project_id: str | None = OptId


class AttachmentOut(BaseModel):
    key: str
    name: str
    size: int | None  # None = generated when sent (report files)
    label: str


class DraftOut(BaseModel):
    subject: str
    body: str
    attachments: list[AttachmentOut]
    suggested: list[ContactOut]  # contacts linked to the project
    smtp_ready: bool
    smtp_problem: str | None
    sender: str | None
    max_attachment_mb: int


class SummaryOut(BaseModel):
    summary: str
    notes: list[str]


class ComposeIn(SourceIn):
    to: list[str] = Field(default_factory=list, max_length=100)
    cc: list[str] = Field(default_factory=list, max_length=100)
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=50000)
    attachments: list[str] = Field(default_factory=list, max_length=20)


class PreviewOut(BaseModel):
    to: list[str]
    cc: list[str]
    sender: str | None
    subject: str
    body: str
    attachments: list[AttachmentOut]
    warnings: list[str]
    content_hash: str
    smtp_ready: bool
    smtp_problem: str | None


class SendIn(ComposeIn):
    content_hash: str = Field(min_length=64, max_length=64)
    confirm: bool = False


class HistoryRow(BaseModel):
    id: str
    kind: Literal["MINUTES", "REPORT", "PROJECT_STATUS"]
    subject: str
    to: list[str]
    cc: list[str]
    attachments: list[str]
    status: Literal["SENT", "FAILED"]
    error: str | None
    sent_at: datetime
    sent_by: str | None = None
    project_id: str | None
    project_name: str | None = None
    meeting_id: str | None = None
    report_id: str | None = None
    source_title: str | None = None


def _sender() -> str | None:
    s = get_settings()
    return f"{s.smtp_from_name} <{s.smtp_from}>" if s.smtp_from else None


def _check_source(db: DB, request: Request, body: SourceIn) -> None:
    """SI-K: mail.send in the report's projects (a meeting report: its meeting) / in the project of a status mail."""
    from app.services.report import service as report_service  # noqa: PLC0415

    user = current_user(request)
    if body.kind == "REPORT" and body.report_id and (r := db.get(Report, body.report_id)) is not None:
        if not report_service.allowed(db, user, r, "mail.send"):
            visible = report_service.allowed(db, user, r, "project.view")
            audit_request(db, request, "ACCESS_DENIED", target_type="report", target_id=r.id, project_id=r.project_id,
                          detail={"permission": "mail.send", "path": request.url.path, "method": request.method, "status": 403 if visible else 404})
            raise HTTPException(403 if visible else 404, "이 작업 권한이 없습니다 (메일 작성·발송)." if visible else "보고서를 찾을 수 없습니다.")
    if body.kind == "PROJECT_STATUS" and body.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "mail.send", body.project_id)


def _att(a: mail.Attachment) -> AttachmentOut:
    return AttachmentOut(key=a.key, name=a.name, size=a.size, label=a.label)


@router.post("/outbound/draft", response_model=DraftOut)
@access.policy("mail.send")
def draft(body: SourceIn, db: DB, request: Request) -> DraftOut:
    """A starting text built from the DB (no AI) and the files that may be attached. Nothing is sent."""
    _check_source(db, request, body)
    try:
        src = mail.load_source(db, body.kind, body.report_id, body.project_id)
        subject, text = mail.draft(db, src)
        atts = mail.available_attachments(db, src)
    except EmailError as exc:
        _raise(exc)
    problem = email_service.config_problem()
    vis = access.Visible(db, current_user(request))
    suggested = [c for c in mail.list_contacts(db, project=src.project.id) if vis.project_ok(c.project_id, c.created_by)] if src.project else []
    return DraftOut(subject=subject, body=text, attachments=[_att(a) for a in atts], suggested=_contacts_out(db, suggested), smtp_ready=problem is None,
                    smtp_problem=problem, sender=_sender(), max_attachment_mb=get_settings().email_max_attachment_mb)


@router.post("/outbound/summary", response_model=SummaryOut)
@access.policy("mail.send")
def summary(body: SourceIn, db: DB, request: Request) -> SummaryOut:
    """Optional AI opening summary from the same draft text; the user edits it before previewing."""
    _check_source(db, request, body)
    try:
        src = mail.load_source(db, body.kind, body.report_id, body.project_id)
        text, notes = mail.ai_summary(db, src)
    except EmailError as exc:
        _raise(exc)
    return SummaryOut(summary=text, notes=notes)


def _prepare(db: DB, b: ComposeIn) -> mail.Prepared:
    return mail.prepare(db, b.kind, b.report_id, b.project_id, b.to, b.cc, b.subject, b.body, b.attachments)


@router.post("/outbound/preview", response_model=PreviewOut)
@access.policy("mail.send")
def preview(body: ComposeIn, db: DB, request: Request) -> PreviewOut:
    """Exactly what would be sent (recipients, subject, body, attachments). Nothing is sent."""
    _check_source(db, request, body)
    try:
        p = _prepare(db, body)
    except EmailError as exc:
        _raise(exc)
    problem = email_service.config_problem()
    return PreviewOut(to=p.to, cc=p.cc, sender=_sender(), subject=p.subject, body=p.body, attachments=[_att(a) for a in p.attachments], warnings=p.warnings,
                      content_hash=p.content_hash, smtp_ready=problem is None, smtp_problem=problem)


@router.post("/outbound/send", response_model=HistoryRow)
@access.policy("mail.send")
def send(body: SendIn, db: DB, request: Request) -> HistoryRow:
    """Sends only with confirm=true and the hash of an unchanged preview."""
    _check_source(db, request, body)
    if not body.confirm:
        raise HTTPException(400, "발송 확인이 필요합니다.")
    try:
        p = _prepare(db, body)
        if p.content_hash != body.content_hash:
            raise EmailError("미리보기 이후 메일 내용, 첨부파일 또는 보고서가 바뀌었습니다. 다시 미리보기를 확인한 뒤 발송하세요.", 409)
        rec = mail.send(db, p, actor(request))
    except EmailError as exc:
        _raise(exc)
    audit_request(db, request, "SEND", target_type="report" if rec.report_id else "project", target_id=rec.report_id or rec.project_id, project_id=rec.project_id,
                  detail={"kind": rec.kind, "to": rec.to, "cc": rec.cc, "subject": rec.subject, "status": rec.status,
                          "attachments": [a["name"] for a in rec.attachments], "report_version": rec.report_version})
    return _rows(db, [], [rec])[0]


def _rows(db: DB, meeting_mails: list[tuple[EmailHistory, Meeting]], outbound: list[OutboundEmail]) -> list[HistoryRow]:
    pids = {m.project_id for _, m in meeting_mails if m.project_id} | {o.project_id for o in outbound if o.project_id}
    names = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    rids = {o.report_id for o in outbound if o.report_id}
    titles = dict(db.execute(select(Report.id, Report.title).where(Report.id.in_(rids))).all()) if rids else {}
    out = [HistoryRow(id=e.id, kind="MINUTES", subject=e.subject, to=e.to, cc=e.cc or [], attachments=[e.attachment] if e.attachment else [], status=e.status,
                      error=e.error, sent_at=e.sent_at, project_id=m.project_id, project_name=names.get(m.project_id), meeting_id=m.id, source_title=m.title)
           for e, m in meeting_mails]
    out += [HistoryRow(id=o.id, kind=o.kind, subject=o.subject, to=o.to, cc=o.cc or [], attachments=[a["name"] for a in o.attachments or []], status=o.status,
                       error=o.error, sent_at=o.sent_at, sent_by=o.sent_by, project_id=o.project_id, project_name=names.get(o.project_id), report_id=o.report_id,
                       source_title=titles.get(o.report_id) if o.report_id else names.get(o.project_id)) for o in outbound]
    return sorted(out, key=lambda r: r.sent_at, reverse=True)


@router.get("/emails/history", response_model=list[HistoryRow])
@access.policy("login")
def history(db: DB, request: Request, project: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None,
            kind: Annotated[str | None, Query(pattern=r"^(MINUTES|REPORT|PROJECT_STATUS)$")] = None,
            status_: Annotated[str | None, Query(alias="status", pattern=r"^(SENT|FAILED)$")] = None) -> list[HistoryRow]:
    """Every mail sent from the app: meeting minutes (email_history) + reports / project status (outbound_emails)."""
    mm, ob = [], []
    vis = access.Visible(db, current_user(request))  # SI-K: mail about what the user may see; their own sends without a project
    if kind in (None, "MINUTES"):
        stmt = select(EmailHistory, Meeting).join(Meeting, Meeting.id == EmailHistory.meeting_id).order_by(EmailHistory.sent_at.desc()).limit(500)
        if project:
            stmt = stmt.where(Meeting.project_id == project)
        if status_:
            stmt = stmt.where(EmailHistory.status == status_)
        mm = list(db.execute(access.where(stmt, vis.meeting_clause())).all())
    if kind in (None, "REPORT", "PROJECT_STATUS"):
        stmt = select(OutboundEmail).order_by(OutboundEmail.sent_at.desc()).limit(500)
        if kind:
            stmt = stmt.where(OutboundEmail.kind == kind)
        if project:
            stmt = stmt.where(OutboundEmail.project_id == project)
        if status_:
            stmt = stmt.where(OutboundEmail.status == status_)
        ob = list(db.scalars(access.where(stmt, vis.owned_clause(OutboundEmail.project_id, OutboundEmail.sent_by))))
    return _rows(db, mm, ob)
