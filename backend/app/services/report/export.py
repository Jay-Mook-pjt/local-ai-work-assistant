"""DOCX (python-docx) and PDF (reportlab + NanumGothic, embedded) export of one report version.

Both files carry the same parts: title, report facts, status (draft → "검토 필요"), sections with their
[S#] citations, the exact tables, and an appendix listing every cited record with its project and date.
Text is always inserted as text (escaped for reportlab's markup), never as markup.
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from xml.sax.saxutils import escape

from app.models import Report, ReportVersion
from app.services.report.kinds import KINDS

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_REF = re.compile(r"\[S\d+\]")
_fonts_ready = False


def _status_line(r: Report, v: ReportVersion) -> str:
    who = "AI 초안" if v.origin == "AI" else "기록 목록 초안" if v.origin == "RECORDS" else f"{v.created_by} 수정"
    state = "확정" if r.status == "FINAL" else "초안 — 검토 필요"
    return f"{state} · v{v.version} ({who}) · {v.created_at.astimezone():%Y-%m-%d %H:%M}"


def _cited(v: ReportVersion) -> list[dict]:
    used = set()
    for s in v.content.get("sections", []):
        used |= {m[1:-1] for m in _REF.findall(s.get("body", ""))}
    return [s for s in v.sources or [] if s["ref"] in used]


def _lines(body: str) -> list[str]:
    return [ln.strip() for ln in (body or "").splitlines() if ln.strip()]


def filename(r: Report, v: ReportVersion, ext: str) -> str:
    safe = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", r.title).strip()[:80] or "보고서"
    return f"{safe} v{v.version}.{ext}"


# ---- DOCX -------------------------------------------------------------------------------------


def _has_style(d, name: str) -> bool:
    try:
        d.styles[name]
    except KeyError:
        return False
    return True


def to_docx(r: Report, v: ReportVersion, form: Path | None = None) -> bytes:
    """form (SI-J): a template's DOCX — its header, footer and styles are kept, its body is replaced by the report.
    Without a form the document is exactly as before."""
    import docx  # noqa: PLC0415
    from docx.shared import Pt  # noqa: PLC0415

    if form is None:
        d = docx.Document()
        style = d.styles["Normal"]
        style.font.name = "맑은 고딕"
        style.font.size = Pt(10.5)
    else:
        d = docx.Document(str(form))
        body = d.element.body
        for el in list(body):
            if not el.tag.endswith("}sectPr"):  # keep the page set-up (and with it the header / footer)
                body.remove(el)

    def heading(text: str, level: int) -> None:
        if _has_style(d, "Title" if level == 0 else f"Heading {level}"):
            d.add_heading(text, level=level)
        else:  # a form without heading styles
            run = d.add_paragraph().add_run(text)
            run.bold = True
            run.font.size = Pt({0: 18, 1: 14}.get(level, 12))

    def para(text: str, style: str | None = None):
        return d.add_paragraph(text, style=style if style and _has_style(d, style) else None)

    heading(r.title, 0)
    p = para(_status_line(r, v))
    p.runs[0].italic = True
    for f in v.content.get("facts", []):
        para(f)
    for s in v.content.get("sections", []):
        heading(s["title"], 1)
        for ln in _lines(s["body"]):
            text = ln[2:] if ln.startswith("- ") else ln
            para(("• " if ln.startswith("- ") and not _has_style(d, "List Bullet") else "") + text, "List Bullet" if ln.startswith("- ") else None)
    for t in v.content.get("tables", []):
        heading(t["title"], 2)
        table = d.add_table(rows=1, cols=len(t["columns"]))
        if _has_style(d, "Table Grid"):
            table.style = "Table Grid"
        for i, c in enumerate(t["columns"]):
            table.rows[0].cells[i].text = c
        for row in t["rows"]:
            cells = table.add_row().cells
            for i, val in enumerate(row):
                cells[i].text = str(val)
    cited = _cited(v)
    if cited:
        heading("근거 자료", 1)
        for s in cited:
            para(f"[{s['ref']}] {s['project_name']} · {s.get('date') or '-'} · {s['title']} — {s['text']}")
    para("이 보고서는 사용자의 업무 기록으로 이 Mac의 로컬 AI가 작성한 초안을 바탕으로 합니다. [S#]는 근거 자료 번호입니다.").runs[0].italic = True
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---- PDF --------------------------------------------------------------------------------------------


def _register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    from reportlab.lib.fonts import addMapping  # noqa: PLC0415
    from reportlab.pdfbase import pdfmetrics  # noqa: PLC0415
    from reportlab.pdfbase.ttfonts import TTFont  # noqa: PLC0415

    pdfmetrics.registerFont(TTFont("NanumGothic", str(FONT_DIR / "NanumGothic-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("NanumGothic-Bold", str(FONT_DIR / "NanumGothic-Bold.ttf")))
    addMapping("NanumGothic", 0, 0, "NanumGothic")
    addMapping("NanumGothic", 1, 0, "NanumGothic-Bold")
    _fonts_ready = True


def to_pdf(r: Report, v: ReportVersion) -> bytes:
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import A4  # noqa: PLC0415
    from reportlab.lib.styles import ParagraphStyle  # noqa: PLC0415
    from reportlab.lib.units import mm  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415

    _register_fonts()
    base = ParagraphStyle("base", fontName="NanumGothic", fontSize=9.5, leading=14, wordWrap="CJK")
    h0 = ParagraphStyle("h0", parent=base, fontName="NanumGothic-Bold", fontSize=16, leading=22, spaceAfter=4)
    h1 = ParagraphStyle("h1", parent=base, fontName="NanumGothic-Bold", fontSize=12, leading=17, spaceBefore=10, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=base, fontName="NanumGothic-Bold", fontSize=10.5, leading=15, spaceBefore=8, spaceAfter=3)
    muted = ParagraphStyle("muted", parent=base, textColor=colors.HexColor("#555555"), fontSize=8.5, leading=12)
    bullet = ParagraphStyle("bullet", parent=base, leftIndent=10, bulletIndent=0)
    cell = ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11.5)
    cell_b = ParagraphStyle("cellb", parent=cell, fontName="NanumGothic-Bold")

    def P(text: str, style=base) -> Paragraph:  # noqa: N802 - reportlab naming
        return Paragraph(escape(str(text)), style)

    story = [P(r.title, h0), P(_status_line(r, v), muted)]
    story += [P(f, muted) for f in v.content.get("facts", [])]
    for s in v.content.get("sections", []):
        story.append(P(s["title"], h1))
        for ln in _lines(s["body"]):
            if ln.startswith("- "):
                story.append(Paragraph(escape(ln[2:]), bullet, bulletText="•"))
            else:
                story.append(P(ln))
    width = A4[0] - 36 * mm
    for t in v.content.get("tables", []):
        story.append(P(t["title"], h2))
        rows = [[Paragraph(escape(c), cell_b) for c in t["columns"]]] + [[Paragraph(escape(str(x)), cell) for x in row] for row in t["rows"]]
        n = len(t["columns"])
        widths = [width / n] * n
        if "업무" in t["columns"] or "내용" in t["columns"]:  # give the text column more room
            i = t["columns"].index("업무") if "업무" in t["columns"] else t["columns"].index("내용")
            widths = [width * 0.14] * n
            widths[i] = width - width * 0.14 * (n - 1)
        tbl = Table(rows, colWidths=widths, repeatRows=1)
        tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEEEEE")),
                                 ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(tbl)
    cited = _cited(v)
    if cited:
        story.append(P("근거 자료", h1))
        story += [P(f"[{s['ref']}] {s['project_name']} · {s.get('date') or '-'} · {s['title']} — {s['text']}", muted) for s in cited]
    story += [Spacer(1, 6), P("이 보고서는 사용자의 업무 기록으로 이 Mac의 로컬 AI가 작성한 초안을 바탕으로 합니다. [S#]는 근거 자료 번호입니다.", muted)]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=r.title, author="Personal AI Work Assistant", subject=KINDS[r.kind].label)

    def footer(canvas, d):  # noqa: ARG001
        canvas.setFont("NanumGothic", 8)
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{canvas.getPageNumber()}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
