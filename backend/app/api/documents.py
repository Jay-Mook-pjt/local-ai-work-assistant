from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Path, Request, Response, status
from fastapi.responses import FileResponse

from app.api.deps import DB, MeetingEdit
from app.core import access
from app.core.security import audit_request
from app.models import Document, Meeting
from app.schemas.meeting import DocumentOut
from app.services import document_service, storage

router = APIRouter(prefix="/api", tags=["documents"])
DocId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _load(db: DB, doc_id: str, request: Request, perm: str = "project.view") -> Document:
    """SI-K: a minutes DOCX follows its meeting."""
    doc = db.get(Document, doc_id)
    m = db.get(Meeting, doc.meeting_id) if doc is not None else None
    if doc is None or m is None:
        raise HTTPException(404, "문서를 찾을 수 없습니다.")
    access.require_on(db, request, perm, m.project_id, m.created_by, not_found="문서를 찾을 수 없습니다.", target=("document", doc.id))
    return doc


@router.post("/meetings/{id}/export", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
@access.policy("meeting.edit")
def export_docx(meeting: MeetingEdit, db: DB) -> DocumentOut:
    """Creates a DOCX from the current (possibly edited) minutes."""
    try:
        return DocumentOut.model_validate(document_service.export(db, meeting))
    except document_service.DocumentError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/documents/{doc_id}/download")
@access.policy("project.view")
def download(doc_id: DocId, db: DB, request: Request) -> FileResponse:
    doc = _load(db, doc_id, request)
    path = storage.resolve(doc.stored_path)
    if not path.exists():
        raise HTTPException(410, "문서 파일이 삭제되었습니다. 다시 생성하세요.")
    # RFC 5987 so Korean filenames survive in every browser.
    disposition = f"attachment; filename=\"meeting-minutes.docx\"; filename*=UTF-8''{quote(doc.filename)}"
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": disposition},
    )


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
@access.policy("meeting.edit")
def delete_document(doc_id: DocId, db: DB, request: Request) -> Response:
    doc = _load(db, doc_id, request, "meeting.edit")
    meta = {"filename": doc.filename, "meeting_id": doc.meeting_id}
    document_service.delete(db, doc)
    audit_request(db, request, "DELETE", target_type="document", target_id=doc_id, detail=meta)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
