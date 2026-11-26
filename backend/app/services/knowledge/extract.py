"""Text extraction per format, keeping where each piece came from.

Every extractor only reads: XLSX values are the cached cell values (formulas are not
evaluated), PPTX/DOCX embedded objects and links are ignored, PDFs are not rendered.
OOXML files are zip archives, so they are checked against zip bombs before parsing.
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from app.services.knowledge import KnowledgeError

log = logging.getLogger(__name__)

MAX_PDF_PAGES = 3000
MAX_XLSX_CELLS = 500_000
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_UNCOMPRESSED = 500 * 1024 * 1024
MAX_ZIP_RATIO = 200  # one entry expanding more than this (and > 10 MB) looks like a zip bomb
MIN_TEXT_CHARS = 20  # less than this (without spaces) → NO_TEXT (e.g. a scanned PDF)
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")

OOXML_MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}


@dataclass
class Block:
    text: str
    location: dict  # group key fields first: page | slide | sheet | section (+ detail such as row / line)
    kind: str = "text"  # text | heading | table | notes


@dataclass
class Extracted:
    blocks: list[Block] = field(default_factory=list)
    page_count: int | None = None  # pages / slides / sheets
    warnings: list[str] = field(default_factory=list)
    unreadable: bool = False  # text came out as wrong characters (PDF font without a Unicode map)

    @property
    def char_count(self) -> int:
        return sum(len(re.sub(r"\s", "", b.text)) for b in self.blocks)


# Characters a Korean/English work document is made of. PDFs whose fonts lack a Unicode map
# extract as glyph ids that land in unrelated scripts (Tamil, Sinhala, …) — indexing that would
# make the document silently unsearchable, so it is reported instead.
_READABLE = re.compile(r"[\u0020-\u007e\u00a0-\u00ff\u1100-\u11ff\u2000-\u206f\u2190-\u25ff\u3000-\u303f\u3130-\u318f"
                       r"\u3200-\u32ff\u4e00-\u9fff\uac00-\ud7a3\uff00-\uffef]")
MIN_READABLE_SHARE = 0.7


def readable_share(text: str) -> float:
    chars = re.sub(r"\s", "", text)
    return 1.0 if not chars else len(_READABLE.findall(chars)) / len(chars)


def clean(text: str) -> str:
    t = _CTRL.sub(" ", text or "").replace(" ", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return "\n".join(line.strip() for line in t.splitlines()).strip()


def _paragraphs(text: str) -> list[str]:
    """Blank-line separated paragraphs; a page with no blank lines falls back to lines."""
    text = clean(text)
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paras) == 1 and text.count("\n") > 8:
        paras = [ln for ln in text.splitlines() if ln.strip()]
    return [re.sub(r"\s*\n\s*", " ", p) for p in paras]


# ---- zip safety (DOCX / XLSX / PPTX) -------------------------------------------------------


def check_ooxml(path: Path, file_type: str) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise KnowledgeError("압축 항목이 너무 많은 파일입니다.", 415)
            total = sum(i.file_size for i in infos)
            if total > MAX_ZIP_UNCOMPRESSED:
                raise KnowledgeError("압축을 풀면 너무 커지는 파일입니다.", 415)
            for i in infos:
                if i.file_size > 10 * 1024 * 1024 and i.compress_size and i.file_size / i.compress_size > MAX_ZIP_RATIO:
                    raise KnowledgeError("비정상적으로 압축된 파일입니다.", 415)
            names = {i.filename for i in infos}
            if "[Content_Types].xml" not in names or OOXML_MAIN_PART[file_type] not in names:
                raise KnowledgeError(f"파일 내용이 .{file_type} 형식이 아닙니다.", 415)
    except zipfile.BadZipFile as exc:
        raise KnowledgeError(f"파일 내용이 .{file_type} 형식이 아닙니다.", 415) from exc


# ---- per format ----------------------------------------------------------------------------


def _pdf(path: Path) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            # Owner-password-only PDFs open with an empty user password; real passwords are not asked for.
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001 - unsupported encryption algorithms raise various errors
                ok = 0
            if not ok:
                raise KnowledgeError("암호가 걸린 PDF는 읽을 수 없습니다. 암호를 해제한 파일을 올려 주세요.", 422)
        n = len(reader.pages)
    except PdfReadError as exc:
        raise KnowledgeError(f"PDF를 읽을 수 없습니다: {exc}", 422) from exc
    if n > MAX_PDF_PAGES:
        raise KnowledgeError(f"PDF가 {MAX_PDF_PAGES}쪽을 넘습니다.", 413)
    out = Extracted(page_count=n)
    failed = 0
    for i, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # noqa: BLE001 - one broken page must not lose the rest
            failed += 1
            log.warning("PDF page %d: %s", i, exc)
            continue
        out.blocks += [Block(p, {"page": i}) for p in _paragraphs(text)]
    if failed:
        out.warnings.append(f"{failed}쪽에서 텍스트를 읽지 못했습니다.")
    if out.blocks and readable_share(" ".join(b.text for b in out.blocks)) < MIN_READABLE_SHARE:
        out.unreadable = True
    return out


def _docx(path: Path) -> Extracted:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(path))
    out = Extracted()
    section: str | None = None
    para_no = 0
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, d)
            text = clean(p.text)
            if not text:
                continue
            para_no += 1
            style = (p.style.name if p.style is not None else "") or ""
            if style.lower().startswith(("heading", "title")) or style.startswith(("제목", "Heading")):
                section = text[:120]
                out.blocks.append(Block(text, {"section": section, "paragraph": para_no}, "heading"))
            else:
                out.blocks.append(Block(text, {"section": section, "paragraph": para_no}))
        elif tag == "tbl":
            for row in Table(el, d).rows:
                cells: list[str] = []
                for c in row.cells:  # merged cells repeat the same text
                    t = clean(c.text).replace("\n", " ")
                    if t and (not cells or cells[-1] != t):
                        cells.append(t)
                if cells:
                    para_no += 1
                    out.blocks.append(Block(" | ".join(cells), {"section": section, "paragraph": para_no}, "table"))
    return out


def _xlsx(path: Path) -> Extracted:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)  # cached values; formulas are not evaluated
    out = Extracted(page_count=len(wb.sheetnames))
    cells = 0
    try:
        for ws in wb.worksheets:
            for r, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells += len(row)
                if cells > MAX_XLSX_CELLS:
                    out.warnings.append(f"셀이 {MAX_XLSX_CELLS:,}개를 넘어 이후 내용은 색인하지 않았습니다.")
                    return out
                vals = [clean(str(v)).replace("\n", " ") for v in row if v is not None and str(v).strip()]
                if vals:
                    out.blocks.append(Block(" | ".join(vals), {"sheet": ws.title, "row": r}, "table"))
    finally:
        wb.close()
    return out


def _pptx_shape_text(shape) -> list[tuple[str, str]]:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    out: list[tuple[str, str]] = []
    if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
        for s in shape.shapes:
            out += _pptx_shape_text(s)
        return out
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        for p in shape.text_frame.paragraphs:
            t = clean(p.text)
            if t:
                out.append((t, "text"))
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            vals = [clean(c.text).replace("\n", " ") for c in row.cells if clean(c.text)]
            if vals:
                out.append((" | ".join(vals), "table"))
    return out


def _pptx(path: Path) -> Extracted:
    from pptx import Presentation

    prs = Presentation(str(path))
    slides = list(prs.slides)
    out = Extracted(page_count=len(slides))
    for i, slide in enumerate(slides, start=1):
        title_shape = slide.shapes.title
        title = clean(title_shape.text) if title_shape is not None and title_shape.has_text_frame else ""
        if title:
            out.blocks.append(Block(title, {"slide": i}, "heading"))
        for shape in slide.shapes:
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            out.blocks += [Block(t, {"slide": i}, kind) for t, kind in _pptx_shape_text(shape)]
        if slide.has_notes_slide:
            notes = clean(slide.notes_slide.notes_text_frame.text if slide.notes_slide.notes_text_frame is not None else "")
            for p in _paragraphs(notes):
                out.blocks.append(Block(p, {"slide": i, "notes": True}, "notes"))
    return out


def decode_text(raw: bytes) -> str:
    if b"\x00" in raw:
        raise KnowledgeError("텍스트 파일이 아닙니다.", 415)
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise KnowledgeError("텍스트 인코딩을 알 수 없습니다. UTF-8로 저장해 올려 주세요.", 415)


def _text(path: Path, markdown: bool) -> Extracted:
    text = decode_text(path.read_bytes())
    out = Extracted()
    section: str | None = None
    buf: list[str] = []
    start = 1

    def flush() -> None:
        if buf:
            t = clean(" ".join(buf))
            if t:
                out.blocks.append(Block(t, {"section": section, "line": start}))
            buf.clear()

    for n, line in enumerate(text.splitlines(), start=1):
        m = _MD_HEADING.match(line) if markdown else None
        if m:
            flush()
            section = clean(m.group(2))[:120]
            out.blocks.append(Block(section, {"section": section, "line": n}, "heading"))
            continue
        if not line.strip():
            flush()
            continue
        if not buf:
            start = n
        buf.append(line.strip())
    flush()
    return out


def extract(path: Path, file_type: str) -> Extracted:
    if file_type in OOXML_MAIN_PART:
        check_ooxml(path, file_type)
    try:
        if file_type == "pdf":
            return _pdf(path)
        if file_type == "docx":
            return _docx(path)
        if file_type == "xlsx":
            return _xlsx(path)
        if file_type == "pptx":
            return _pptx(path)
        if file_type in ("txt", "md"):
            return _text(path, markdown=file_type == "md")
    except KnowledgeError:
        raise
    except Exception as exc:  # noqa: BLE001 - malformed files raise many library-specific errors
        log.warning("Extraction failed (%s): %s", file_type, exc)
        raise KnowledgeError(f"문서를 읽는 중 오류가 발생했습니다: {type(exc).__name__}", 422) from exc
    raise KnowledgeError(f"지원하지 않는 형식입니다: {file_type}", 415)
