"""Quality evaluation of the work-document search (PHASE F).

A fixed synthetic document set for one project plus a decoy project using the same words.
Expected sections were written down before looking at results. Synonym queries (no shared
word with the answer) are measured separately: lexical search is expected to miss them, and
their recall is the input to the embedding-model decision.

  pytest tests/test_knowledge.py -k eval      # asserts thresholds
  python -m tests.knowledge_eval              # prints the table and writes a report
"""

from __future__ import annotations

if __name__ == "__main__":  # pragma: no cover
    # Must run before ANY app import: the DB engine and storage root come from the environment.
    import os as _os
    import tempfile as _tempfile

    _tmp = _tempfile.mkdtemp(prefix="lawa-kb-")
    _os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/eval.db"
    _os.environ["STORAGE_DIR"] = f"{_tmp}/storage"
    _os.environ["LOG_DIR"] = f"{_tmp}/logs"

import io
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import GlossaryTerm, Project
from tests.history_eval import _refuse_real_database

DOCS_A = {
    "계획": ("테스트 계획서.md", """# 목적
방카슈랑스 상품설명서와 약관의 자동 검증 체계를 구축한다.

# 범위
연금보험 3종과 종신보험 2종을 1차 대상으로 한다.

# 일정
11월 말까지 체크메이트 재검증을 마치고 12월 둘째 주에 전 상품에 적용한다.

# 위험 요소
테스트 서버 사양이 부족해 성능 테스트가 지연될 수 있다.
"""),
    "계산": ("금액 계산 규칙.md", """# 반올림 규칙
보험료는 원 단위에서 사사오입한다. 기존 절사 방식은 폐기한다.

# 날짜 형식
날짜는 YYYY-MM-DD 형식으로 쓰고 구분자는 하이픈을 사용한다.

# 통화 표기
금액은 천 단위마다 쉼표를 넣는다.
"""),
    "RPA": ("RPA 운영 가이드.md", """# 수행봇 스케줄
수행봇은 매일 오전 6시에 실행하고 장애가 나면 담당자에게 문자를 보낸다.

# 계정 관리
봇 계정 비밀번호는 90일마다 변경한다.

# 로그 보관
실행 로그는 1년 동안 보관한다.
"""),
    "보고": ("보고서 작성 지침.md", """# 결과 보고서
주간 결과 보고서는 금요일 오후 3시까지 제출한다. 템플릿은 최윤아가 작성한다.

# 결함 분류
결함은 치명, 주요, 경미 3단계로 분류한다.
"""),
    "서버": ("서버 구성.md", """# 테스트 서버
테스트 서버는 2대이며 CPU 16코어, 메모리 64GB이다.

# 증설 계획
예산이 확정되면 서버 1대를 추가로 증설한다.
"""),
    "운영": ("회의 운영 규칙.md", """# 회의록
회의록은 회의가 끝난 뒤 하루 안에 참석자에게 공유한다.
"""),
}
DOCS_B = {  # decoy project: same vocabulary, different content
    "B계산": ("변액 계산 규칙.md", "# 반올림 규칙\n변액보험 적립금은 소수점 셋째 자리에서 절사한다. 사사오입은 쓰지 않는다.\n"),
    "B서버": ("변액 서버.md", "# 테스트 서버\n변액 테스트 서버 증설 예산은 내년으로 미룬다. 수행봇은 오전 7시에 실행한다.\n"),
}

# query → (expected "doc#section" set, also-acceptable set)
QUERIES: list[tuple[str, set[str], set[str]]] = [
    ("사사오입", {"계산#반올림 규칙"}, set()),
    ("반올림 규칙", {"계산#반올림 규칙"}, set()),
    ("체크메이트 재검증 일정", {"계획#일정"}, set()),
    ("CheckMATE 재검증", {"계획#일정"}, set()),  # glossary alias
    ("수행봇 실행 시간", {"RPA#수행봇 스케줄"}, set()),
    ("봇 계정 비밀번호", {"RPA#계정 관리"}, {"RPA#수행봇 스케줄"}),
    ("결과 보고서 제출 기한", {"보고#결과 보고서"}, set()),
    ("결함 분류 기준", {"보고#결함 분류"}, set()),
    ("테스트 서버 사양", {"서버#테스트 서버", "계획#위험 요소"}, {"서버#증설 계획"}),
    ("서버 증설 예산", {"서버#증설 계획"}, {"서버#테스트 서버"}),
    ("날짜 형식", {"계산#날짜 형식"}, set()),
    ("연금보험 대상", {"계획#범위"}, set()),
    ("로그 보관 기간", {"RPA#로그 보관"}, set()),
    ("쉼표 표기", {"계산#통화 표기"}, set()),
]
NO_MATCH = ["해외 여행 경비 정산", "신입 사원 교육 일정표"]
# No word in common with the answer: lexical search should miss these (embedding candidates).
SYNONYMS: list[tuple[str, set[str]]] = [
    ("금액 끝자리 처리 방식", {"계산#반올림 규칙"}),
    ("자동화 로봇 가동 시각", {"RPA#수행봇 스케줄"}),
    ("PC 성능 부족", {"서버#테스트 서버", "계획#위험 요소"}),
    ("암호 교체 주기", {"RPA#계정 관리"}),
    ("문서 공유 기한", {"운영#회의록"}),
]


def _refuse_real_storage() -> None:
    from app.config import PROJECT_ROOT, get_settings  # noqa: PLC0415

    root = Path(get_settings().storage_dir).resolve()
    if root.is_relative_to((PROJECT_ROOT / "storage").resolve()):
        raise RuntimeError(f"refusing to write evaluation files into the real storage: {root}")


def seed(db: Session) -> dict:
    from app.services.knowledge import index  # noqa: PLC0415

    _refuse_real_database(db)
    _refuse_real_storage()
    a = Project(project_code="KB-A", name="방카슈랑스 테스트 자동화")
    b = Project(project_code="KB-B", name="변액보험 (다른 프로젝트)")
    db.add_all([a, b])
    db.add(GlossaryTerm(term="CheckMATE", description="테스트 자동화 도구", aliases=["체크메이트"]))
    db.commit()
    keys: dict[str, str] = {}
    for project, docs in ((a, DOCS_A), (b, DOCS_B)):
        for key, (name, body) in docs.items():
            doc = index.save_upload(db, project.id, io.BytesIO(body.encode()), name, "text/markdown")
            index.index_document(db, doc.id)
            keys[doc.id] = key
    return {"A": a, "B": b, "keys": keys}


def evaluate(db: Session, data: dict, *, semantic: bool = False) -> dict:
    from app.services import history_search as hs  # noqa: PLC0415
    from app.services.knowledge import search as ks  # noqa: PLC0415

    keys = data["keys"]
    b_docs = {d for d, k in keys.items() if k.startswith("B")}

    def run(q: str) -> list[tuple[str, str]]:
        if semantic:  # PI-6 hybrid: word-search results first, similar-meaning ones added after them
            hits = ks.search(db, data["A"].id, q, kinds={"DOCUMENT"}, limit=10, use_semantic=True).documents
        else:
            hits, _ = ks.search_documents(db, data["A"].id, hs.build_query(db, title=q), limit=10)
        return [(h.document.id, f"{keys[h.document.id]}#{h.chunk.location.get('section')}") for h in hits]

    rows, hit1, rec3, rr, returned, ok, leaks = [], 0, 0, 0.0, 0, 0, 0
    for q, expected, acceptable in QUERIES:
        res = run(q)
        labels = [lbl for _, lbl in res]
        leaks += sum(1 for d, _ in res if d in b_docs)
        rank = next((i + 1 for i, lbl in enumerate(labels) if lbl in expected), None)
        hit1 += rank == 1
        rec3 += bool(rank and rank <= 3)
        rr += 1 / rank if rank else 0
        returned += len(labels)
        ok += sum(1 for lbl in labels if lbl in expected | acceptable)
        rows.append((q, sorted(expected), labels[:3], rank))
    no_match = {q: run(q) for q in NO_MATCH}
    syn = [(q, sorted(exp), [lbl for _, lbl in run(q)][:3]) for q, exp in SYNONYMS]
    syn_hits = sum(1 for (_, exp, got) in syn if set(got) & set(exp))
    n = len(QUERIES)
    return {
        "hit@1": hit1 / n, "recall@3": rec3 / n, "mrr": rr / n, "precision": ok / returned if returned else 0.0,
        "decoy_leaks": leaks, "no_match_ok": all(not v for v in no_match.values()), "synonym_recall@3": syn_hits / len(SYNONYMS),
        "rows": rows, "synonyms": syn, "no_match": no_match,
    }


def report(r: dict) -> str:
    lines = [
        "# 업무 문서 검색 평가 (PHASE F)", "",
        "합성 문서 6개(프로젝트 A) + 같은 단어를 쓰는 다른 프로젝트 문서 2개. 정답은 결과를 보기 전에 정했습니다.", "",
        f"- hit@1 **{r['hit@1']:.2f}** · recall@3 **{r['recall@3']:.2f}** · MRR {r['mrr']:.2f} · 정밀도 {r['precision']:.2f}",
        f"- 다른 프로젝트 문서 노출 {r['decoy_leaks']}건 · 관련 없는 질의 결과 없음 {'예' if r['no_match_ok'] else '아니요'}",
        f"- 동의어 질의(같은 단어 없음) recall@3 **{r['synonym_recall@3']:.2f}**", "",
        "| 질의 | 정답 | 상위 3개 | 정답 순위 |", "|---|---|---|---|",
    ]
    for q, exp, top, rank in r["rows"]:
        lines.append(f"| {q} | {', '.join(exp)} | {', '.join(top) or '-'} | {rank or '없음'} |")
    lines += ["", "## 동의어 질의", "", "| 질의 | 정답 | 상위 3개 |", "|---|---|---|"]
    for q, exp, top in r["synonyms"]:
        lines.append(f"| {q} | {', '.join(exp)} | {', '.join(top) or '-'} |")
    lines += ["", "## 관련 없는 질의", ""] + [f"- {q}: {len(v)}건" for q, v in r["no_match"].items()]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":  # pragma: no cover - manual report
    from datetime import datetime

    from app.config import PROJECT_ROOT
    from app.db.session import SessionLocal, init_db

    init_db()
    with SessionLocal() as s:
        result = evaluate(s, seed(s))
    text = report(result)
    print(text)
    out = PROJECT_ROOT / "docs" / "test-reports" / f"{datetime.now():%Y%m%d-%H%M}-knowledge-search.md"
    out.write_text(text, encoding="utf-8")
    print(f"report: {out}")
