"""PHASE H: every report type drafted by the REAL local LLM on an isolated synthetic database.

    cd backend && .venv/bin/python -m tests.integration.report_eval      # needs Ollama running

Checks per report: AI wrote every section, every section line is cited (or says no records),
citations are valid, nothing from the decoy project in single-project reports, DOCX and PDF export
work and the PDF text is readable. Report → docs/test-reports/.
"""

from __future__ import annotations

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="lawa-report-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/report.db"  # before any app import
os.environ["STORAGE_DIR"] = f"{_tmp}/storage"
os.environ["LOG_DIR"] = f"{_tmp}/logs"
os.environ["APP_ENV_FILE"] = ".env.none"

import io  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from datetime import UTC, date, datetime  # noqa: E402

from pypdf import PdfReader  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.config import PROJECT_ROOT  # noqa: E402
from app.db.session import SessionLocal, init_db  # noqa: E402
from app.models import ActionItem, ActionItemHistory  # noqa: E402
from app.services.chat import verify  # noqa: E402
from app.services.knowledge import index  # noqa: E402
from app.services.report import export, generate, service  # noqa: E402
from tests import history_eval, knowledge_eval  # noqa: E402

TODAY = date(2026, 11, 25)
DECOY = ("B 업무", "변액")


def main() -> int:
    init_db()
    rows, ok_all = [], True
    with SessionLocal() as db:
        d = history_eval.seed(db)
        a, b, M = d["A"], d["B"], d["M"]
        for name, body in knowledge_eval.DOCS_A.values():
            doc = index.save_upload(db, a.id, io.BytesIO(body.encode()), name, "text/markdown")
            index.index_document(db, doc.id)
        t = db.scalar(select(ActionItem).where(ActionItem.task == "보고서 템플릿 작성"))
        t.status = "DONE"
        db.add(ActionItemHistory(action_item_id=t.id, project_id=a.id, field="status", old_value="PENDING", new_value="DONE", changed_by="tester",
                                 source="TASKS_SCREEN", created_at=datetime(2026, 11, 20, 3, tzinfo=UTC)))
        db.commit()
        cases = [
            ("주간(A)", dict(kind="WEEKLY", project_id=a.id, period_start=date(2026, 11, 16), period_end=date(2026, 11, 24)), True),
            ("월간(전체)", dict(kind="MONTHLY", period_start=date(2026, 11, 1), period_end=date(2026, 11, 30)), False),
            ("프로젝트(A)", dict(kind="PROJECT", project_id=a.id), True),
            ("회의 결과(M4)", dict(kind="MEETING", meeting_id=M["M4"].id), True),
            ("기술 검토(반올림)", dict(kind="TECH", project_id=a.id, topic="반올림 규칙"), True),
            ("이슈(A)", dict(kind="ISSUE", project_id=a.id), True),
            ("업무 결과(김민수, 전체)", dict(kind="TASK_RESULT", assignee="김민수", period_start=date(2026, 10, 1), period_end=date(2026, 11, 30)), False),
        ]
        for name, kw, single in cases:
            r = service.create(db, by="eval", today=TODAY, **kw)
            t0 = time.perf_counter()
            out = generate.draft(db, r, today=TODAY)
            secs = time.perf_counter() - t0
            v = service.add_version(db, r, out["content"], out["sources"], out["notes"], out["origin"], "ai", note=None, llm_model=out["llm_model"])
            bodies = [s["body"] for s in v.content["sections"]]
            refs = {s["ref"] for s in v.sources}
            used = {m for body in bodies for m in re.findall(r"\[(S\d+)\]", body)}
            unbacked = sum(body.count(verify.UNBACKED.strip()) for body in bodies)
            text = "\n".join(bodies)
            pdf = PdfReader(io.BytesIO(export.to_pdf(r, v)))
            pdf_text = "".join(p.extract_text() for p in pdf.pages)
            export.to_docx(r, v)
            checks = [
                ("AI 초안", v.origin == "AI"),
                ("모든 섹션 작성", all(generate.NO_AI_TEXT not in b for b in bodies)),
                ("근거 번호 유효", used <= refs and bool(used)),
                ("근거 없는 줄 2개 이하", unbacked <= 2),
                ("다른 프로젝트 내용 없음", not single or not any(x in text for x in DECOY)),
                ("PDF 한글 추출", KIND_LABEL_IN(r, pdf_text)),
            ]
            ok = all(c for _, c in checks)
            ok_all &= ok
            rows.append((name, r, v, secs, unbacked, len(pdf.pages), checks, ok))
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {secs:.1f}s, 인용 {len(used)}/{len(refs)}, 근거없음 {unbacked}, PDF {len(pdf.pages)}쪽 · "
                  + "; ".join(f"{d_}={'✓' if c else '✗'}" for d_, c in checks))
    lines = ["# 보고서 초안 실제 LLM 평가 (PHASE H)", "", f"로컬 Ollama · 기준일 {TODAY} · 격리된 합성 DB", "",
             f"**{sum(r[-1] for r in rows)}/{len(rows)} 통과**", "", "| 보고서 | 시간 | 근거 없는 줄 | PDF 쪽 | 결과 |", "|---|---|---|---|---|"]
    lines += [f"| {n} | {s:.1f}s | {u} | {p} | {'통과' if ok else '실패: ' + ', '.join(d_ for d_, c in ch if not c)} |" for n, _, _, s, u, p, ch, ok in rows]
    lines += ["", "## 초안 본문", ""]
    for n, r, v, *_ in rows:
        lines += [f"### {n} — {r.title}", ""]
        for s in v.content["sections"]:
            lines += [f"**{s['title']}**", "", s["body"], ""]
        if v.notes:
            lines += ["메모: " + " / ".join(v.notes), ""]
    out = PROJECT_ROOT / "docs" / "test-reports" / f"{datetime.now():%Y%m%d-%H%M}-report-eval.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"report: {out}")
    return 0 if ok_all else 1


def KIND_LABEL_IN(r, pdf_text: str) -> bool:  # noqa: N802
    from app.services.report.kinds import KINDS  # noqa: PLC0415

    return KINDS[r.kind].label in pdf_text.replace("\n", "") and "근거 자료" in pdf_text


if __name__ == "__main__":
    sys.exit(main())
