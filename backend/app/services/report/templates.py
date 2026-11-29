"""SI-J: report templates.

A template picks, orders and renames the sections of one report kind and may add the user's own sections
(custom_1 …) with a short writing guide for the AI. It can also carry a DOCX form (header, footer, logo, styles):
the exported Word file is written into a copy of that form. project_id NULL = a common template (admin);
otherwise a project's own (PM·PL). The built-in sections in kinds.py are the default and are never changed here.
Templates are switched off (active=False), never deleted; an uploaded form file is never deleted either
(a new upload is stored beside the old one).
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from pathlib import Path
from typing import Any, BinaryIO

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Project, Report, ReportTemplate
from app.services.report import ReportError
from app.services.report.kinds import KINDS

MAX_SECTIONS = 15
MAX_DOCX_BYTES = 5 * 1024 * 1024
CUSTOM = re.compile(r"^custom_([1-9]|1[0-9]|20)$")
BUILTIN_PREFIX = "builtin:"


def builtin(kind: str) -> dict:
    k = KINDS[kind]
    return {"id": f"{BUILTIN_PREFIX}{kind}", "kind": kind, "kind_label": k.label, "name": f"{k.label} 기본", "project_id": None, "builtin": True,
            "sections": [{"key": key, "title": title, "guide": None} for key, title in k.sections], "docx_filename": None, "docx_size": None,
            "active": True, "created_by": None, "created_at": None, "updated_at": None}


def out(t: ReportTemplate) -> dict:
    return {"id": t.id, "kind": t.kind, "kind_label": KINDS[t.kind].label if t.kind in KINDS else t.kind, "name": t.name, "project_id": t.project_id,
            "builtin": False, "sections": t.sections, "docx_filename": t.docx_filename, "docx_size": t.docx_size, "active": t.active, "created_by": t.created_by,
            "created_at": t.created_at.isoformat(), "updated_at": t.updated_at.isoformat()}


def get(db: Session, template_id: str) -> ReportTemplate:
    t = db.get(ReportTemplate, template_id)
    if t is None:
        raise ReportError("보고서 템플릿을 찾을 수 없습니다.", 404)
    return t


def _one_line(s: Any, n: int) -> str:
    return " ".join(str(s or "").split())[:n]


def clean_sections(kind: str, sections: list[dict]) -> list[dict]:
    """Keys from the kind or custom_1 … custom_20, unique; a title for each; an optional one-line guide."""
    if kind not in KINDS:
        raise ReportError("알 수 없는 보고서 종류입니다.", 422)
    if not sections:
        raise ReportError("섹션을 하나 이상 두세요.", 422)
    if len(sections) > MAX_SECTIONS:
        raise ReportError(f"섹션은 {MAX_SECTIONS}개까지 둘 수 있습니다.", 422)
    allowed = {k for k, _ in KINDS[kind].sections}
    seen, outl = set(), []
    for s in sections:
        key = str(s.get("key") or "").strip()
        if key not in allowed and not CUSTOM.match(key):
            raise ReportError(f"이 보고서 종류에 없는 섹션입니다: {key}", 422)
        if key in seen:
            raise ReportError(f"같은 섹션이 두 번 있습니다: {key}", 422)
        seen.add(key)
        title = _one_line(s.get("title"), 100)
        if not title:
            raise ReportError("섹션 제목을 입력하세요.", 422)
        guide = _one_line(s.get("guide"), 300) or None
        if CUSTOM.match(key) and not guide:
            raise ReportError(f"추가 섹션 ‘{title}’에는 무엇을 쓸지 작성 지침을 적으세요.", 422)
        outl.append({"key": key, "title": title, "guide": guide})
    return outl


def list_for(db: Session, *, kind: str | None, project_id: str | None, include_inactive: bool = False) -> list[dict]:
    """Built-in default(s), then common templates, then the project's own."""
    q = select(ReportTemplate)
    q = q.where(or_(ReportTemplate.project_id.is_(None), ReportTemplate.project_id == project_id)) if project_id else q.where(ReportTemplate.project_id.is_(None))
    if kind:
        q = q.where(ReportTemplate.kind == kind)
    if not include_inactive:
        q = q.where(ReportTemplate.active.is_(True))
    rows = list(db.scalars(q.order_by(ReportTemplate.project_id.is_not(None), ReportTemplate.kind, ReportTemplate.name)))
    kinds = [kind] if kind else list(KINDS)
    return [builtin(k) for k in kinds] + [out(t) for t in rows]


def create(db: Session, *, kind: str, name: str, project_id: str | None, sections: list[dict], by: str) -> ReportTemplate:
    if project_id and db.get(Project, project_id) is None:
        raise ReportError("프로젝트를 찾을 수 없습니다.", 404)
    name = _one_line(name, 200)
    if not name:
        raise ReportError("템플릿 이름을 입력하세요.", 422)
    t = ReportTemplate(kind=kind, name=name, project_id=project_id, sections=clean_sections(kind, sections), created_by=by)
    db.add(t)
    db.commit()
    return t


def update(db: Session, t: ReportTemplate, *, name: str | None = None, sections: list[dict] | None = None, active: bool | None = None) -> ReportTemplate:
    if name is not None:
        name = _one_line(name, 200)
        if not name:
            raise ReportError("템플릿 이름을 입력하세요.", 422)
        t.name = name
    if sections is not None:
        t.sections = clean_sections(t.kind, sections)
    if active is not None:
        t.active = active
    db.commit()
    return t


def _check_docx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise ReportError("DOCX 파일이 아닙니다.", 422)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            if "word/document.xml" not in names:
                raise ReportError("Word 문서(DOCX)가 아닙니다.", 422)
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                raise ReportError("매크로가 들어 있는 문서는 양식으로 쓸 수 없습니다.", 422)
            if sum(i.file_size for i in z.infolist()) > 50 * MAX_DOCX_BYTES:
                raise ReportError("압축을 풀면 너무 큰 문서입니다.", 422)
    except zipfile.BadZipFile as exc:
        raise ReportError("손상된 DOCX 파일입니다.", 422) from exc
    import docx  # noqa: PLC0415

    try:
        docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - any parse failure means the file cannot be used as a form
        raise ReportError("Word에서 열 수 없는 문서입니다.", 422) from exc


def save_docx(db: Session, t: ReportTemplate, stream: BinaryIO, filename: str | None) -> ReportTemplate:
    """Checks the extension, size, ZIP structure (no macros) and that python-docx opens it; stored under a generated
    name (the user's file name is kept only as a label)."""
    name = Path(filename or "").name
    if not name.lower().endswith(".docx"):
        raise ReportError("양식은 .docx 파일만 올릴 수 있습니다.", 422)
    data = stream.read(MAX_DOCX_BYTES + 1)
    if len(data) > MAX_DOCX_BYTES:
        raise ReportError(f"양식 파일은 {MAX_DOCX_BYTES // 1024 // 1024}MB까지 올릴 수 있습니다.", 413)
    _check_docx(data)
    sha = hashlib.sha256(data).hexdigest()
    rel = Path("report_templates") / f"{t.id}-{sha[:12]}.docx"
    path = get_settings().storage_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    t.docx_path, t.docx_filename, t.docx_sha256, t.docx_size = str(rel), _one_line(name, 255), sha, len(data)
    db.commit()
    return t


def clear_docx(db: Session, t: ReportTemplate) -> ReportTemplate:
    """Stops using the form (the stored file stays)."""
    t.docx_path = t.docx_filename = t.docx_sha256 = None
    t.docx_size = None
    db.commit()
    return t


def docx_file(t: ReportTemplate | None) -> Path | None:
    if t is None or not t.docx_path:
        return None
    root = get_settings().storage_dir.resolve()
    p = (root / t.docx_path).resolve()
    if root not in p.parents or not p.is_file():  # never outside the storage folder
        return None
    if hashlib.sha256(p.read_bytes()).hexdigest() != t.docx_sha256:
        return None  # changed on disk: not used
    return p


def check_for_report(db: Session, template_id: str, kind: str, project_id: str | None) -> ReportTemplate:
    t = get(db, template_id)
    if not t.active:
        raise ReportError("사용 중지된 템플릿입니다.", 409)
    if t.kind != kind:
        raise ReportError("보고서 종류와 템플릿 종류가 다릅니다.", 422)
    if t.project_id and t.project_id != project_id:
        raise ReportError("다른 프로젝트의 템플릿입니다.", 422)
    return t


def sections_for(db: Session, r: Report) -> list[dict]:
    """The report's sections: its template's (even if the template was switched off later), else the kind's."""
    t = db.get(ReportTemplate, r.template_id) if r.template_id else None
    if t is not None and t.kind == r.kind:
        return t.sections
    return [{"key": k, "title": title, "guide": None} for k, title in KINDS[r.kind].sections]


def template_of(db: Session, r: Report) -> ReportTemplate | None:
    return db.get(ReportTemplate, r.template_id) if r.template_id else None
