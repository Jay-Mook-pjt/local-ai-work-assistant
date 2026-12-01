"""Upload validation, storage, indexing job, and document lifecycle (PHASE F)."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import KnowledgeChunk, KnowledgeDocument, Meeting, Project, new_id, utcnow
from app.services import background_jobs, history_search, storage
from app.services.audio_service import safe_display_name
from app.services.knowledge import FILE_TYPES, KnowledgeError
from app.services.knowledge.chunk import chunk
from app.services.knowledge.extract import MIN_TEXT_CHARS, OOXML_MAIN_PART, check_ooxml, decode_text, extract

log = logging.getLogger(__name__)
KNOWLEDGE_DIR = "knowledge"
JOB_KIND = "document_index"
READ = 1024 * 1024
GENERIC_MIME = {"", "application/octet-stream"}
ALLOWED_MIME = {
    "pdf": {"application/pdf", "application/x-pdf"},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/zip"},
    "xlsx": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/zip"},
    "pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation", "application/zip"},
    "txt": {"text/plain"},
    "md": {"text/markdown", "text/x-markdown", "text/plain"},
}
CANONICAL_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}


def terms(text_: str) -> tuple[str, int]:
    """FTS `terms` column: the same particle-stripped words + Hangul bigrams as the meeting search."""
    feats = [f for w in history_search.words(text_) for f in history_search.features(w)]
    return " ".join(feats), len(feats)


def _get_project(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise KnowledgeError("프로젝트를 찾을 수 없습니다.", 404)
    return p


def _check_meeting(db: Session, meeting_id: str | None, project_id: str | None) -> None:
    if not meeting_id:
        return
    m = db.get(Meeting, meeting_id)
    if m is None or m.project_id is None or m.project_id != project_id:
        raise KnowledgeError("관련 회의는 같은 프로젝트의 회의만 지정할 수 있습니다.", 422)


def _signature_ok(path: Path, ext: str, head: bytes) -> None:
    if ext == "pdf":
        if b"%PDF-" not in head[:1024]:
            raise KnowledgeError("파일 내용이 .pdf 형식이 아닙니다.", 415)
    elif ext in OOXML_MAIN_PART:
        if not head.startswith(b"PK\x03\x04"):
            raise KnowledgeError(f"파일 내용이 .{ext} 형식이 아닙니다.", 415)
        check_ooxml(path, ext)
    else:
        decode_text(path.read_bytes())


def save_upload(db: Session, project_id: str, stream: BinaryIO, filename: str | None, content_type: str | None, *,
                title: str | None = None, meeting_id: str | None = None, uploaded_by: str | None = None) -> KnowledgeDocument:
    s = get_settings()
    _get_project(db, project_id)
    _check_meeting(db, meeting_id, project_id)
    name = safe_display_name(filename)
    ext = Path(name).suffix.lower().lstrip(".")
    if not name or ext not in FILE_TYPES:
        raise KnowledgeError(f"지원하지 않는 형식입니다. ({', '.join(t.upper() for t in FILE_TYPES)}만 가능)", 415)
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime not in ALLOWED_MIME[ext] and mime not in GENERIC_MIME:
        raise KnowledgeError(f"파일 형식({mime})이 확장자(.{ext})와 맞지 않습니다.", 415)

    max_bytes = s.max_document_mb * 1024 * 1024
    doc_id = new_id()
    folder = storage.resolve(KNOWLEDGE_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{doc_id}.uploading"
    final = folder / f"{doc_id}.{ext}"
    digest = hashlib.sha256()
    size, head = 0, b""
    try:
        with tmp.open("wb") as out:
            while block := stream.read(READ):
                if len(head) < 1024:
                    head += block[: 1024 - len(head)]
                size += len(block)
                if size > max_bytes:
                    raise KnowledgeError(f"파일 크기가 {s.max_document_mb}MB를 초과합니다.", 413)
                digest.update(block)
                out.write(block)
        if size == 0:
            raise KnowledgeError("빈 파일입니다.")
        _signature_ok(tmp, ext, head)
        sha = digest.hexdigest()
        dup = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.project_id == project_id, KnowledgeDocument.sha256 == sha))
        if dup is not None:
            raise KnowledgeError(f"같은 파일이 이미 이 프로젝트에 등록되어 있습니다: {dup.title}", 409)
        tmp.replace(final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    doc = KnowledgeDocument(
        id=doc_id, project_id=project_id, meeting_id=meeting_id or None, title=(title or "").strip()[:255] or Path(name).stem[:255] or name,
        original_filename=name, stored_path=storage.relative(final), file_type=ext, mime_type=CANONICAL_MIME[ext], size_bytes=size,
        sha256=sha, uploaded_by=uploaded_by, text_status="PENDING", status_message="색인 대기 중",
    )
    db.add(doc)
    db.commit()
    try:
        background_jobs.enqueue(db, JOB_KIND, payload={"document_id": doc.id}, project_id=project_id, target_type="knowledge_document",
                                target_id=doc.id, dedupe_key=f"doc:{doc.id}", created_by=uploaded_by or "user")
    except background_jobs.DuplicateJobError:
        pass
    log.info("Stored knowledge document %s (%s, %d bytes) for project %s", doc.id, ext, size, project_id)
    return doc


# ---- indexing ---------------------------------------------------------------------------------


def _drop_index(db: Session, doc_id: str) -> None:
    db.execute(text("DELETE FROM chunks_fts WHERE source_kind = 'KNOWLEDGE' AND chunk_id IN (SELECT id FROM knowledge_chunks WHERE document_id = :d)"), {"d": doc_id})
    db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id))


def index_document(db: Session, doc_id: str) -> dict:
    """Extract → chunk → store chunks + FTS rows. Replaces any previous index of the document.

    Expected problems (encrypted PDF, broken file, no text) end in text_status FAILED / NO_TEXT
    with a message for the user; they are not job failures."""
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise background_jobs.JobFailed("문서를 찾을 수 없습니다(삭제되었을 수 있습니다).")
    path = storage.resolve(doc.stored_path)
    _drop_index(db, doc.id)
    try:
        if not path.exists():
            raise KnowledgeError("원본 파일이 없습니다.", 410)
        ex = extract(path, doc.file_type)
    except KnowledgeError as exc:
        doc.text_status, doc.status_message, doc.chunk_count, doc.char_count, doc.indexed_at = "FAILED", str(exc), 0, 0, utcnow()
        db.commit()
        return {"text_status": "FAILED", "message": str(exc)}
    doc.page_count = ex.page_count
    doc.char_count = ex.char_count
    if ex.unreadable:
        doc.text_status, doc.chunk_count, doc.indexed_at = "NO_TEXT", 0, utcnow()
        doc.status_message = ("PDF에 글자 정보(유니코드 대응표)가 없어 텍스트가 깨져 나옵니다. 원본 프로그램에서 PDF로 다시 저장하거나 "
                              "DOCX 등 원본 형식으로 올려 주세요.")
        db.commit()
        return {"text_status": "NO_TEXT", "reason": "unreadable"}
    if ex.char_count < MIN_TEXT_CHARS:
        doc.text_status, doc.chunk_count, doc.indexed_at = "NO_TEXT", 0, utcnow()
        doc.status_message = "추출할 텍스트가 없습니다. 스캔한 이미지 PDF라면 텍스트가 포함된 파일로 다시 올려 주세요(문자 인식은 지원하지 않습니다)."
        db.commit()
        return {"text_status": "NO_TEXT"}
    chunks = chunk(ex.blocks)
    for c in chunks:
        t, n = terms(c.text)
        row = KnowledgeChunk(document_id=doc.id, project_id=doc.project_id, position=c.position, location=c.location, text=c.text, token_count=n)
        db.add(row)
        db.flush()
        db.execute(text("INSERT INTO chunks_fts (terms, chunk_id, project_id, source_kind) VALUES (:t, :c, :p, 'KNOWLEDGE')"),
                   {"t": t, "c": row.id, "p": doc.project_id})
    doc.text_status, doc.chunk_count, doc.indexed_at = "EXTRACTED", len(chunks), utcnow()
    doc.status_message = " ".join(ex.warnings) or None
    db.commit()
    log.info("Indexed knowledge document %s: %d chunk(s), %d chars", doc.id, len(chunks), ex.char_count)
    return {"text_status": "EXTRACTED", "chunks": len(chunks), "chars": ex.char_count}


def _job(ctx: background_jobs.Ctx) -> dict | None:
    doc_id = (ctx.job.payload or {}).get("document_id")
    if not doc_id:
        raise background_jobs.JobFailed("문서 ID가 없습니다.")
    ctx.progress(10, "텍스트 추출 중")
    try:
        out = index_document(ctx.db, doc_id)
        from app.services import semantic  # noqa: PLC0415

        doc = ctx.db.get(KnowledgeDocument, doc_id)
        semantic.enqueue_safely(ctx.db, doc.project_id if doc else None)  # PI-6: vectors for the new paragraphs
        return out
    except background_jobs.JobFailed:
        raise
    except Exception as exc:
        ctx.db.rollback()
        doc = ctx.db.get(KnowledgeDocument, doc_id)
        if doc is not None:
            doc.text_status, doc.status_message = "FAILED", f"색인 중 오류가 발생했습니다. 다시 색인해 보세요. ({type(exc).__name__})"
            ctx.db.commit()
        raise


background_jobs.register(JOB_KIND, _job)


def reindex(db: Session, doc: KnowledgeDocument, by: str | None = None) -> None:
    try:
        background_jobs.enqueue(db, JOB_KIND, payload={"document_id": doc.id}, project_id=doc.project_id, target_type="knowledge_document",
                                target_id=doc.id, dedupe_key=f"doc:{doc.id}", created_by=by or "user")
    except background_jobs.DuplicateJobError as exc:
        raise KnowledgeError("이미 색인 중입니다.", 409) from exc
    doc.text_status, doc.status_message = "PENDING", "색인 대기 중"
    db.commit()


# ---- lifecycle ------------------------------------------------------------------------------


def get(db: Session, doc_id: str) -> KnowledgeDocument:
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise KnowledgeError("문서를 찾을 수 없습니다.", 404)
    return doc


CATEGORIES = {"DEV_GUIDE": "개발 가이드", "API_SPEC": "API 명세", "DESIGN": "설계 문서", "INCIDENT": "장애 · 해결 사례", "OPERATION": "운영 매뉴얼",
              "OTHER": "기타"}  # role-based workspace PHASE 6


def update_document(db: Session, doc: KnowledgeDocument, *, title: str | None = None, project_id: str | None = None, meeting_id: str | None = None,
           fields: set[str], category: str | None = None) -> KnowledgeDocument:
    """Rename / move to another project / link a meeting / set the kind (PHASE 6). Moving re-scopes every chunk at once."""
    if "category" in fields:
        if category is not None and category not in CATEGORIES:
            raise KnowledgeError("알 수 없는 문서 종류입니다.", 422)
        doc.category = category
    if "title" in fields:
        t = (title or "").strip()
        if not t:
            raise KnowledgeError("문서 제목을 입력하세요.", 422)
        doc.title = t[:255]
    if "project_id" in fields and project_id != doc.project_id:
        if project_id is None:
            raise KnowledgeError("문서를 옮길 프로젝트를 선택하세요.", 422)
        _get_project(db, project_id)
        sha_dup = db.scalar(select(KnowledgeDocument.id).where(KnowledgeDocument.project_id == project_id, KnowledgeDocument.sha256 == doc.sha256,
                                                              KnowledgeDocument.id != doc.id))
        if sha_dup:
            raise KnowledgeError("옮길 프로젝트에 같은 파일이 이미 있습니다.", 409)
        doc.project_id = project_id
        doc.meeting_id = None  # a meeting link never crosses projects
        doc.verified_by, doc.verified_at = None, None  # PHASE 6: "verified" was confirmed for the old project only
        db.execute(update(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id).values(project_id=project_id))
        db.execute(text("UPDATE chunks_fts SET project_id = :p WHERE source_kind = 'KNOWLEDGE' AND chunk_id IN "
                        "(SELECT id FROM knowledge_chunks WHERE document_id = :d)"), {"p": project_id, "d": doc.id})
    if "meeting_id" in fields:
        _check_meeting(db, meeting_id, doc.project_id)
        doc.meeting_id = meeting_id or None
    db.commit()
    return doc


def set_verified(db: Session, doc: KnowledgeDocument, *, verified: bool, by: str) -> KnowledgeDocument:
    """PHASE 6: confirm a document as verified knowledge (or take it back). A person decides — never the AI, and never the
    person who uploaded it (checked by the caller, which also checks knowledge.verify)."""
    if doc.project_id is None:
        raise KnowledgeError("프로젝트에 속한 문서만 검증할 수 있습니다.", 422)
    if verified:
        doc.verified_by, doc.verified_at = by, utcnow()
    else:
        doc.verified_by, doc.verified_at = None, None
    db.commit()
    return doc


def remove(db: Session, doc: KnowledgeDocument) -> None:
    path = doc.stored_path
    _drop_index(db, doc.id)
    db.delete(doc)
    db.commit()
    try:
        storage.resolve(path).unlink(missing_ok=True)
    except storage.UnsafePathError:
        log.warning("Refused to delete a file outside storage: %s", path)


def unlink_project(db: Session, project_id: str) -> int:
    """Project deleted → its documents are kept but no longer belong to (or are searched from) any project."""
    ids = list(db.scalars(select(KnowledgeDocument.id).where(KnowledgeDocument.project_id == project_id)))
    if not ids:
        return 0
    db.execute(text("UPDATE chunks_fts SET project_id = NULL WHERE source_kind = 'KNOWLEDGE' AND project_id = :p"), {"p": project_id})
    db.execute(update(KnowledgeChunk).where(KnowledgeChunk.project_id == project_id).values(project_id=None))
    db.execute(update(KnowledgeDocument).where(KnowledgeDocument.project_id == project_id).values(project_id=None, meeting_id=None))
    return len(ids)
