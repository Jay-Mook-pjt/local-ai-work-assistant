"""Work documents (upload · list · detail · download · delete) and project search (PHASE F)."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.agents.project_memory_agent import SOURCE_LABEL
from app.api.deps import DB
from app.config import get_settings
from app.core import access
from app.core.security import actor, audit_request, current_user
from app.models import KnowledgeChunk, KnowledgeDocument, Meeting, Project
from app.schemas.knowledge import (
    DocumentSearchHit,
    KnowledgeChunkOut,
    KnowledgeDocumentDetail,
    KnowledgeDocumentOut,
    KnowledgeDocumentUpdate,
    MeetingSearchHitOut,
    SearchIn,
    SearchOut,
    VerifyIn,
)
from app.services import storage
from app.services.knowledge import KnowledgeError
from app.services.knowledge import index as kindex
from app.services.knowledge import search as ksearch

router = APIRouter(prefix="/api", tags=["knowledge"])
Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _err(exc: KnowledgeError) -> HTTPException:
    return HTTPException(exc.status_code, str(exc))


def _out(db: DB, docs: list[KnowledgeDocument], model=KnowledgeDocumentOut, request: Request | None = None) -> list:
    user = current_user(request) if request is not None else None
    pids = {d.project_id for d in docs if d.project_id}
    may_verify = {pid: access.can(db, user, "knowledge.verify", pid) for pid in pids} if user is not None else {}
    mids = {d.meeting_id for d in docs if d.meeting_id}
    pnames = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()) if pids else {}
    mtitles = dict(db.execute(select(Meeting.id, Meeting.title).where(Meeting.id.in_(mids))).all()) if mids else {}
    out = []
    for d in docs:
        o = model.model_validate(d)
        o.project_name = pnames.get(d.project_id)
        o.meeting_title = mtitles.get(d.meeting_id)
        o.can_verify = bool(d.project_id and may_verify.get(d.project_id) and d.uploaded_by != user.username)
        out.append(o)
    return out


def _load(db: DB, doc_id: str, request: Request, perm: str = "project.view") -> KnowledgeDocument:
    """SI-K: a document of a project → the permission there (deleting: also its uploader); without a project → its uploader and ADMIN."""
    try:
        doc = kindex.get(db, doc_id)
    except KnowledgeError as exc:
        raise _err(exc) from exc
    access.require_on(db, request, perm, doc.project_id, doc.uploaded_by, owner_too=perm == "doc.delete", not_found="문서를 찾을 수 없습니다.",
                      target=("knowledge_document", doc.id))
    return doc


def _in_deliverable(db, doc_id: str) -> bool:
    """SI-F: a file that is a deliverable version stays (its version history depends on it)."""
    from app.services.si import deliverable  # noqa: PLC0415

    return deliverable.documents_in_use(db, doc_id) > 0


def _in_test_evidence(db, doc_id: str) -> bool:
    """SI-I: a file attached as evidence of a test result stays with that result."""
    from app.services.si import quality  # noqa: PLC0415

    return quality.evidence_in_use(db, doc_id) > 0


@router.post("/projects/{project_id}/documents", response_model=KnowledgeDocumentOut, status_code=status.HTTP_201_CREATED)
@access.policy("doc.upload")
def upload_document(
    project_id: Id, db: DB, request: Request, file: UploadFile = File(...),
    title: Annotated[str | None, Form(max_length=255)] = None,
    meeting_id: Annotated[str | None, Form(pattern=r"^[0-9a-f]{32}$")] = None,
) -> KnowledgeDocumentOut:
    limit = get_settings().max_document_mb * 1024 * 1024
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit + 1024 * 1024:
        raise HTTPException(413, f"파일 크기가 {get_settings().max_document_mb}MB를 초과합니다.")
    try:
        doc = kindex.save_upload(db, project_id, file.file, file.filename, file.content_type, title=title, meeting_id=meeting_id,
                                 uploaded_by=actor(request))
    except KnowledgeError as exc:
        raise _err(exc) from exc
    finally:
        file.file.close()
    audit_request(db, request, "DOCUMENT_UPLOAD", target_type="knowledge_document", target_id=doc.id, project_id=project_id,
                  detail={"filename": doc.original_filename, "size": doc.size_bytes, "sha256": doc.sha256})
    return _out(db, [doc])[0]


@router.get("/projects/{project_id}/documents", response_model=list[KnowledgeDocumentOut])
@access.policy("project.view")
def project_documents(project_id: Id, db: DB) -> list[KnowledgeDocumentOut]:
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    docs = list(db.scalars(select(KnowledgeDocument).where(KnowledgeDocument.project_id == project_id).order_by(KnowledgeDocument.uploaded_at.desc())))
    return _out(db, docs)


@router.get("/knowledge-documents", response_model=list[KnowledgeDocumentOut])
@access.policy("login")
def all_documents(
    db: DB,
    request: Request,
    project: Annotated[str | None, Query(pattern=r"^([0-9a-f]{32}|none)$")] = None,
    status_: Annotated[str | None, Query(alias="status", pattern=r"^(PENDING|EXTRACTED|NO_TEXT|FAILED)$")] = None,
    file_type: Annotated[str | None, Query(pattern=r"^(pdf|docx|xlsx|pptx|txt|md)$")] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    category: Annotated[str | None, Query(pattern=r"^(DEV_GUIDE|API_SPEC|DESIGN|INCIDENT|OPERATION|OTHER|none)$")] = None,
    verified: bool | None = None,
) -> list[KnowledgeDocumentOut]:
    stmt = select(KnowledgeDocument).order_by(KnowledgeDocument.uploaded_at.desc())
    if project == "none":
        stmt = stmt.where(KnowledgeDocument.project_id.is_(None))
    elif project:
        stmt = stmt.where(KnowledgeDocument.project_id == project)
    if status_:
        stmt = stmt.where(KnowledgeDocument.text_status == status_)
    if file_type:
        stmt = stmt.where(KnowledgeDocument.file_type == file_type)
    if category:  # PHASE 6
        stmt = stmt.where(KnowledgeDocument.category.is_(None) if category == "none" else KnowledgeDocument.category == category)
    if verified is not None:
        stmt = stmt.where(KnowledgeDocument.verified_at.is_not(None) if verified else KnowledgeDocument.verified_at.is_(None))
    if q and q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(KnowledgeDocument.title.ilike(like, escape="\\") | KnowledgeDocument.original_filename.ilike(like, escape="\\"))
    stmt = access.where(stmt, access.Visible(db, current_user(request)).owned_clause(KnowledgeDocument.project_id, KnowledgeDocument.uploaded_by))
    return _out(db, list(db.scalars(stmt.limit(500))), request=request)


@router.get("/knowledge-documents/{doc_id}", response_model=KnowledgeDocumentDetail)
@access.policy("project.view")
def document_detail(doc_id: Id, db: DB, request: Request) -> KnowledgeDocumentDetail:
    doc = _load(db, doc_id, request)
    out = _out(db, [doc], KnowledgeDocumentDetail, request=request)[0]
    chunks = db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id).order_by(KnowledgeChunk.position))
    out.chunks = [KnowledgeChunkOut(id=c.id, position=c.position, location=c.location or {}, location_label=ksearch.location_label(c.location), text=c.text)
                  for c in chunks]
    return out


@router.patch("/knowledge-documents/{doc_id}", response_model=KnowledgeDocumentOut)
@access.policy("doc.upload")
def update_document(doc_id: Id, body: KnowledgeDocumentUpdate, db: DB, request: Request) -> KnowledgeDocumentOut:
    doc = _load(db, doc_id, request, "doc.upload")
    if "project_id" in body.model_fields_set and body.project_id != doc.project_id and _in_deliverable(db, doc.id):
        raise HTTPException(409, "산출물 버전으로 쓰이는 문서는 다른 프로젝트로 옮길 수 없습니다.")
    if "project_id" in body.model_fields_set and body.project_id != doc.project_id and _in_test_evidence(db, doc.id):
        raise HTTPException(409, "테스트 결과의 증적으로 쓰이는 문서는 다른 프로젝트로 옮길 수 없습니다.")
    if "project_id" in body.model_fields_set and body.project_id and body.project_id != doc.project_id and db.get(Project, body.project_id) is not None:
        access.require(db, request, "doc.upload", body.project_id)  # SI-K: moving it in = uploading it there
    before = {"title": doc.title, "project_id": doc.project_id, "meeting_id": doc.meeting_id, "category": doc.category}
    try:
        kindex.update_document(db, doc, title=body.title, project_id=body.project_id, meeting_id=body.meeting_id, fields=body.model_fields_set,
                               category=body.category)
    except KnowledgeError as exc:
        db.rollback()
        raise _err(exc) from exc
    after = {"title": doc.title, "project_id": doc.project_id, "meeting_id": doc.meeting_id, "category": doc.category}
    changed = {k: [before[k], after[k]] for k in before if before[k] != after[k]}
    if changed:
        audit_request(db, request, "DOCUMENT_UPDATE", target_type="knowledge_document", target_id=doc.id, project_id=doc.project_id, detail=changed)
    return _out(db, [doc], request=request)[0]


@router.post("/knowledge-documents/{doc_id}/verify", response_model=KnowledgeDocumentOut)
@access.policy("knowledge.verify")
def verify_document(doc_id: Id, body: VerifyIn, db: DB, request: Request) -> KnowledgeDocumentOut:
    """PHASE 6: confirm a document (e.g. a solved incident) as verified knowledge, or take that back. PM / PL of the
    document's project, never the person who uploaded it, never the AI."""
    doc = _load(db, doc_id, request, "knowledge.verify")
    user = current_user(request)
    if doc.uploaded_by and doc.uploaded_by == user.username:
        raise HTTPException(403, "문서를 올린 사람은 직접 검증할 수 없습니다. 다른 PM · PL이 확인해야 합니다.")
    try:
        kindex.set_verified(db, doc, verified=body.verified, by=user.display_name or user.username)
    except KnowledgeError as exc:
        raise _err(exc) from exc
    audit_request(db, request, "KNOWLEDGE_VERIFY" if body.verified else "KNOWLEDGE_UNVERIFY", target_type="knowledge_document", target_id=doc.id,
                  project_id=doc.project_id, detail={"title": doc.title})
    return _out(db, [doc], request=request)[0]


@router.post("/knowledge-documents/{doc_id}/reindex", response_model=KnowledgeDocumentOut)
@access.policy("doc.upload")
def reindex_document(doc_id: Id, db: DB, request: Request) -> KnowledgeDocumentOut:
    doc = _load(db, doc_id, request, "doc.upload")
    try:
        kindex.reindex(db, doc, actor(request))
    except KnowledgeError as exc:
        raise _err(exc) from exc
    return _out(db, [doc])[0]


@router.get("/knowledge-documents/{doc_id}/download")
@access.policy("project.view")
def download_document(doc_id: Id, db: DB, request: Request) -> FileResponse:
    doc = _load(db, doc_id, request)
    path = storage.resolve(doc.stored_path)
    if not path.exists():
        raise HTTPException(410, "원본 파일이 없습니다.")
    disposition = f"attachment; filename=\"document.{doc.file_type}\"; filename*=UTF-8''{quote(doc.original_filename)}"
    # Always a download (never rendered inline), so an uploaded file cannot run in the app's origin.
    return FileResponse(path, media_type=doc.mime_type, headers={"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff"})


@router.delete("/knowledge-documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("doc.delete")
def delete_document(doc_id: Id, db: DB, request: Request) -> Response:
    doc = _load(db, doc_id, request, "doc.delete")
    if _in_deliverable(db, doc.id):
        raise HTTPException(409, "산출물 버전으로 쓰이는 문서는 지울 수 없습니다. 산출물 화면에서 확인하세요.")
    if _in_test_evidence(db, doc.id):
        raise HTTPException(409, "테스트 결과의 증적으로 쓰이는 문서는 지울 수 없습니다. 품질 화면에서 확인하세요.")
    detail = {"title": doc.title, "filename": doc.original_filename, "sha256": doc.sha256}
    project_id = doc.project_id
    kindex.remove(db, doc)
    audit_request(db, request, "DELETE", target_type="knowledge_document", target_id=doc_id, project_id=project_id, detail=detail)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/search", response_model=SearchOut)
@access.policy("project.view")
def search(body: SearchIn, db: DB, request: Request) -> SearchOut:
    """Search one project's meetings and documents. Results never include another project's records."""
    if db.get(Project, body.project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    access.require(db, request, "project.view", body.project_id)  # SI-K
    if body.date_from and body.date_to and body.date_from > body.date_to:
        raise HTTPException(422, "시작일이 종료일보다 늦습니다.")
    r = ksearch.search(db, body.project_id, body.query, kinds=set(body.kinds), date_from=body.date_from, date_to=body.date_to,
                       document_ids=body.document_ids, limit=body.limit, file_types=set(body.file_types) if body.file_types else None)
    dbest = max((h.score for h in r.documents), default=1) or 1
    mbest = max((h.score for h in r.meetings), default=1) or 1
    return SearchOut(
        project_id=body.project_id,
        query_words=r.query_words,
        documents=[
            DocumentSearchHit(document_id=h.document.id, document_title=h.document.title, file_type=h.document.file_type, chunk_id=h.chunk.id,
                              location=h.chunk.location or {}, location_label=ksearch.location_label(h.chunk.location), snippet=h.snippet, text=h.chunk.text,
                              matched=h.matched, score=round(h.score, 4), relative=round(h.score / dbest, 3) if h.match == "LEXICAL" else 0.0,
                              match=h.match, similarity=h.similarity)
            for h in r.documents
        ],
        meetings=[
            MeetingSearchHitOut(meeting_id=h.unit.meeting.id, meeting_title=h.unit.meeting.title, meeting_date=h.unit.meeting.meeting_date,
                                source_type=h.unit.source_type, source_label=SOURCE_LABEL.get(h.unit.source_type, h.unit.source_type),
                                source_record_id=h.unit.source_record_id, timestamp=h.unit.timestamp, snippet=h.snippet, matched=h.matched,
                                score=round(h.score, 4), relative=round(h.score / mbest, 3) if h.match == "LEXICAL" else 0.0, match=h.match,
                                similarity=h.similarity)
            for h in r.meetings
        ],
        searched_documents=r.searched_documents,
        searched_meetings=r.searched_meetings,
        note=r.note,
        semantic=r.semantic,
    )


# ---- PI-6: semantic search status / switch -------------------------------------------------------

from pydantic import BaseModel as _BM  # noqa: E402

from app.services import semantic as _sem  # noqa: E402
from app.services import settings_service as _settings  # noqa: E402


class SemanticStatus(_BM):
    enabled: bool
    model: str
    installed: bool | None  # None: Ollama not reachable
    covered: int | None = None  # this project's texts with a vector
    total: int | None = None
    pending: bool = False  # an embedding job is waiting / running


class SemanticSwitch(_BM):
    enabled: bool


def _installed(model: str) -> bool | None:
    from app.services import llm_service  # noqa: PLC0415

    try:
        names = llm_service.installed_models()
    except Exception:  # noqa: BLE001
        return None
    return any(n == model or n.split(":")[0] == model.split(":")[0] for n in names)


@router.get("/knowledge/semantic", response_model=SemanticStatus)
@access.policy("login")
def semantic_status(db: DB, request: Request, project_id: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> SemanticStatus:
    from app.services import background_jobs  # noqa: PLC0415

    model = _sem.model_name()
    out = SemanticStatus(enabled=_sem.enabled(db), model=model, installed=_installed(model))
    if project_id:
        if db.get(Project, project_id) is None:
            raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
        access.require(db, request, "project.view", project_id)  # SI-K
        out.covered, out.total = _sem.coverage(db, project_id)
        out.pending = db.scalar(select(background_jobs.BackgroundJob.id).where(
            background_jobs.BackgroundJob.dedupe_key == f"{_sem.JOB_KIND}:{project_id}", background_jobs.BackgroundJob.status.in_(background_jobs.ACTIVE))) is not None
    return out


@router.put("/knowledge/semantic", response_model=SemanticStatus)
@access.policy("admin")
def semantic_switch(body: SemanticSwitch, db: DB, request: Request) -> SemanticStatus:
    """Turns the meaning-based part of the search on / off (word search always runs)."""
    _settings.set_value(db, _sem.SETTING, "on" if body.enabled else "off")
    audit_request(db, request, "SETTINGS_UPDATE", target_type="setting", target_id=_sem.SETTING, detail={"enabled": body.enabled})
    return semantic_status(db, request)


@router.post("/projects/{project_id}/semantic-index", response_model=SemanticStatus)
@access.policy("intel.manage")
def semantic_index(project_id: Id, db: DB, request: Request) -> SemanticStatus:
    """Queues vectors for this project's paragraphs and meeting records that do not have one yet (worker)."""
    if db.get(Project, project_id) is None:
        raise HTTPException(404, "프로젝트를 찾을 수 없습니다.")
    if not _sem.enabled(db):
        raise HTTPException(409, "의미 기반 검색이 꺼져 있습니다.")
    _sem.enqueue(db, project_id)
    return semantic_status(db, request, project_id)
