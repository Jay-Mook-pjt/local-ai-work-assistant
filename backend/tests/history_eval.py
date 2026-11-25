"""Quality evaluation of the project past-meeting search (PHASE 8-4).

A fixed synthetic project history (8 meetings) plus a decoy project with almost the
same vocabulary. Each query has the meetings a person would expect, decided before
looking at results. Metrics: hit@1, recall@3, MRR, decoy leakage, future-meeting leakage.

  pytest tests/test_history_search.py        # asserts thresholds
  python -m tests.history_eval               # prints the table and writes a report
"""

from __future__ import annotations

if __name__ == "__main__":  # pragma: no cover
    # Must run before ANY app import: the DB engine is created from DATABASE_URL at import time.
    import os as _os
    import tempfile as _tempfile

    _tmp = _tempfile.mkdtemp(prefix="lawa-hist-")
    _os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/eval.db"
    _os.environ["STORAGE_DIR"] = f"{_tmp}/storage"
    _os.environ["LOG_DIR"] = f"{_tmp}/logs"

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.models import ActionItem, GlossaryTerm, Meeting, MeetingMinutes, Project, Transcript

TODAY = date(2026, 12, 1)  # the "new" meeting's date


def _meeting(db: Session, project: Project, key: str, d: date, title: str, *, summary: str, discussion: list[tuple[str, str]] = (), decisions: list[str] = (),
             actions: list[tuple[str, str, str]] = (), issues: list[str] = (), checks: list[str] = (), transcript: list[str] = ()) -> Meeting:
    m = Meeting(title=title, meeting_date=d, attendees=["박정우", "이지은", "김민수", "최윤아"], agenda=[t for t, _ in discussion], status="COMPLETED", project_id=project.id)
    db.add(m)
    db.flush()
    db.add(MeetingMinutes(
        meeting_id=m.id, meeting_summary=summary,
        discussion_items=[{"topic": t, "content": c, "speaker": "미확인", "timestamp": "00:01:00"} for t, c in discussion],
        decisions=[{"content": c, "evidence": c, "timestamp": "00:05:00"} for c in decisions],
        open_issues=list(issues), next_meeting_checks=list(checks),
    ))
    for i, (task, who, status) in enumerate(actions):
        db.add(ActionItem(meeting_id=m.id, position=i, task=task, assignee=who, deadline="미확인", status=status, timestamp="00:03:00", project_id=project.id))
    if transcript:
        segs = [{"start": 30.0 * i, "end": 30.0 * i + 25, "text": t, "speaker": f"화자 {i % 2 + 1}"} for i, t in enumerate(transcript)]
        db.add(Transcript(meeting_id=m.id, language="ko", model="test", segments=segs, full_text=" ".join(transcript)))
    return m


def _refuse_real_database(db: Session) -> None:
    """Synthetic data must never reach the user's database (database/ under the project root)."""
    from pathlib import Path  # noqa: PLC0415

    from app.config import PROJECT_ROOT  # noqa: PLC0415

    target = Path(db.get_bind().url.database or "").resolve()
    if target.is_relative_to((PROJECT_ROOT / "database").resolve()):
        raise RuntimeError(f"refusing to seed evaluation data into the real database: {target}")


def seed(db: Session) -> dict:
    _refuse_real_database(db)
    a = Project(project_code="BANCA", name="방카슈랑스 테스트 자동화", keywords=["CheckMATE", "상품설명서"], status="IN_PROGRESS")
    b = Project(project_code="DECOY", name="변액보험 검증 (다른 프로젝트)", keywords=["CheckMATE"], status="IN_PROGRESS")
    db.add_all([a, b])
    db.add(GlossaryTerm(term="CheckMATE", description="테스트 자동화 도구", aliases=["체크메이트", "첵메이트"]))
    db.flush()
    M = {}
    M["M1"] = _meeting(db, a, "M1", date(2026, 10, 6), "착수 회의", summary="테스트 자동화 범위를 정의하고 상품설명서 검증 대상을 선정했다.",
                       discussion=[("자동화 범위", "상품설명서와 약관 검증을 자동화 대상으로 한다."), ("검증 대상 선정", "연금보험 3종을 1차 대상으로 검토했다.")],
                       decisions=["1차 검증 대상은 연금보험 3종으로 한다."], actions=[("대상 상품 목록 정리", "박정우", "DONE")])
    M["M2"] = _meeting(db, a, "M2", date(2026, 10, 13), "CheckMATE 도입 회의", summary="CheckMATE 도구 설치와 테스트 서버 구성을 논의했다.",
                       discussion=[("CheckMATE 설치", "CheckMATE 설치를 완료했고 라이선스를 확인했다."), ("테스트 서버 구성", "테스트 서버를 1대 구성했다.")],
                       actions=[("테스트 서버 계정 발급 요청", "이지은", "DONE")], issues=["테스트 서버 사양이 부족하다."])
    M["M3"] = _meeting(db, a, "M3", date(2026, 10, 20), "약관 대조 자동화 회의", summary="약관 PDF 파싱 오류와 약관 대조 방식을 논의했다.",
                       discussion=[("약관 대조", "약관 PDF를 파싱할 때 표가 깨지는 오류가 있다.")],
                       decisions=["약관은 OCR 대신 원본 텍스트를 사용한다."], actions=[("약관 원본 텍스트 수급", "박정우", "PENDING")])
    M["M4"] = _meeting(db, a, "M4", date(2026, 10, 27), "CheckMATE 오류 분석 회의", summary="CheckMATE 테스트에서 발견된 오류 2건의 원인을 분석했다.",
                       discussion=[("오류 분석", "금액 반올림 오류와 날짜 형식 오류 2건이 발견되었다.")],
                       decisions=["금액 반올림 규칙은 원 단위 절사로 통일한다."], actions=[("CheckMATE 오류 재검증", "이지은", "IN_PROGRESS")],
                       transcript=["지난주 테스트에서 오류가 두 건 나왔습니다.", "하나는 금액 끝자리 처리 방식 차이 때문입니다.", "날짜는 연월일 구분자가 달라서 생긴 문제예요.",
                                   "재검증은 이지은 대리님이 맡아 주세요."])
    M["M5"] = _meeting(db, a, "M5", date(2026, 11, 3), "일정 점검 회의", summary="전체 일정을 점검하고 적용 시점을 확정했다.",
                       discussion=[("일정 점검", "현재 진척률은 60%이다.")], decisions=["12월 둘째 주까지 전 상품에 자동화를 적용한다."],
                       actions=[("일정표 업데이트", "김민수", "DONE")])
    M["M6"] = _meeting(db, a, "M6", date(2026, 11, 10), "보고서 양식 회의", summary="테스트 결과 보고서 양식을 논의했다.",
                       discussion=[("결과 보고서", "결과 보고서 양식 초안을 검토했다.")], actions=[("보고서 템플릿 작성", "최윤아", "PENDING")],
                       issues=["보고서 담당자가 정해지지 않았다."])
    M["M7"] = _meeting(db, a, "M7", date(2026, 11, 17), "테스트 서버 증설 회의", summary="테스트 서버 증설 예산과 성능 테스트 지연을 논의했다.",
                       discussion=[("서버 증설", "증설 예산 확인이 필요하다."), ("성능 테스트", "서버 부족으로 성능 테스트가 지연되고 있다.")],
                       decisions=["서버 증설은 예산 확정 전까지 보류한다."], issues=["성능 테스트 지연"])
    M["M8"] = _meeting(db, a, "M8", date(2026, 11, 24), "RPA 연계 회의", summary="RPA 수행봇과 테스트 결과 연동을 논의했다.",
                       discussion=[("RPA 연동", "RPA 수행봇이 테스트 결과를 받아 후속 처리를 한다.")], actions=[("RPA 수행봇 스케줄 조정", "김민수", "PENDING")])
    # after the new meeting's date: must never be "past"
    M["FUTURE"] = _meeting(db, a, "FUTURE", date(2026, 12, 8), "향후 CheckMATE 오류 회의", summary="CheckMATE 오류 재검증 결과 공유 예정",
                           actions=[("미래 업무", "김민수", "PENDING")])
    # decoy project: same words, must never appear in project A's results
    for i, (title, text) in enumerate([
        ("CheckMATE 오류 재검증 회의", "CheckMATE 오류 재검증과 금액 반올림 규칙을 논의했다."),
        ("약관 대조 회의", "약관 대조와 약관 원본 텍스트 수급을 논의했다."),
        ("테스트 서버 증설 회의", "테스트 서버 증설 예산을 논의했다."),
        ("보고서 양식 회의", "결과 보고서 양식 담당자를 논의했다."),
    ]):
        _meeting(db, b, f"B{i}", date(2026, 11, 20 + i), title, summary=text, decisions=[text], actions=[(f"B 업무 {i}", "김민수", "PENDING")], issues=[text])
    db.commit()
    return {"A": a, "B": b, "M": M}


@dataclass
class Case:
    name: str
    agenda: list[str]
    expected: list[str]  # first = the meeting that should rank first
    title: str = ""


CASES = [
    Case("CheckMATE 재검증", ["CheckMATE 오류 재검증 결과"], ["M4", "M2"]),
    Case("약관 대조", ["약관 대조 진행 상황"], ["M3"]),
    Case("서버 증설", ["테스트 서버 증설 예산"], ["M7", "M2"]),
    Case("보고서 담당", ["결과 보고서 양식 담당자 지정"], ["M6"]),
    Case("RPA 연동", ["RPA 수행봇 연동 점검"], ["M8"]),
    Case("일정", ["전체 일정 점검 및 12월 적용 계획"], ["M5"]),
    Case("반올림 규칙", ["반올림 규칙 변경 여부"], ["M4"]),
    Case("조사·띄어쓰기·STT 표기", ["체크메이트 오류를 재검증한 결과는"], ["M4", "M2"]),
    Case("원문에만 있는 표현", ["금액 끝자리 처리"], ["M4"]),
    Case("관련 없음", ["연말 회식 장소"], []),
]

# Same meaning, no shared words: lexical search is expected to miss these. Reported
# separately (not part of the pass thresholds) to decide whether vector search is needed.
SEMANTIC_CASES = [
    Case("동의어: 산출물 문서 포맷", ["산출물 문서 포맷 확정"], ["M6"]),
    Case("동의어: 장비 구매 비용", ["장비 구매 비용 승인"], ["M7"]),
]


def evaluate(db: Session, data: dict) -> dict:
    from app.services import history_search  # noqa: PLC0415

    key_of = {m.id: k for k, m in data["M"].items()}
    a = data["A"]
    rows, hit1, rec3, rr = [], 0, 0.0, 0.0
    leaks, future, scored = 0, 0, 0
    flagged, flagged_ok = 0, 0
    semantic = []
    for c in SEMANTIC_CASES:
        r = history_search.search(db, a.id, title=c.title, agenda=c.agenda, keywords=a.keywords, before=TODAY)
        rel = [key_of.get(h.meeting.id, "?") for h in r.meetings if h.relevance > 0]
        semantic.append({"case": c.name, "agenda": c.agenda[0], "expected": c.expected, "relevant": rel, "found": bool(rel) and rel[0] == c.expected[0]})
    for c in CASES:
        r = history_search.search(db, a.id, title=c.title, agenda=c.agenda, keywords=a.keywords, before=TODAY)
        ranked = [key_of.get(h.meeting.id, "?") for h in r.meetings]
        relevant = [key_of.get(h.meeting.id, "?") for h in r.meetings if h.relevance > 0]
        all_ids = {h.meeting.id for h in r.meetings} | {u.meeting.id for u in r.evidence + r.pending_actions + r.decisions + r.issues}
        leaks += sum(1 for i in all_ids if key_of.get(i, "?").startswith("B"))
        future += sum(1 for i in all_ids if key_of.get(i) == "FUTURE")
        if c.expected:
            flagged += len(relevant)
            flagged_ok += len(set(relevant) & set(c.expected))
            scored += 1
            ok1 = bool(ranked) and ranked[0] == c.expected[0]
            hit1 += ok1
            rec3 += len(set(ranked[:3]) & set(c.expected)) / len(c.expected)
            rr += next((1 / (i + 1) for i, k in enumerate(ranked) if k == c.expected[0]), 0)
            verdict = "✅" if ok1 else "❌"
        else:
            ok1 = not relevant
            verdict = "✅" if ok1 else "❌"
        rows.append({"case": c.name, "agenda": c.agenda[0], "expected": c.expected, "ranked": ranked[:5], "relevant": relevant, "terms": r.query_terms[:8],
                     "reason": r.meetings[0].reasons if r.meetings else [], "ok": ok1, "verdict": verdict})
    return {
        "rows": rows,
        "hit@1": round(hit1 / scored, 3),
        "recall@3": round(rec3 / scored, 3),
        "mrr": round(rr / scored, 3),
        "decoy_leaks": leaks,
        "future_leaks": future,
        "no_match_ok": all(r["ok"] for r in rows if not r["expected"]),
        "related_precision": round(flagged_ok / flagged, 3) if flagged else 1.0,
        "semantic": semantic,
    }


if __name__ == "__main__":  # pragma: no cover - manual report
    from app.db.session import SessionLocal, init_db

    init_db()
    with SessionLocal() as s:
        data = seed(s)
        res = evaluate(s, data)
    lines = ["| 사례 | 안건 | 기대 | 결과 순위 (상위 5) | 관련성 있음 | 판정 |", "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        lines.append(f"| {r['case']} | {r['agenda']} | {', '.join(r['expected']) or '없음'} | {', '.join(r['ranked'])} | {', '.join(r['relevant']) or '없음'} | {r['verdict']} |")
    summary = (f"hit@1 {res['hit@1']} · recall@3 {res['recall@3']} · MRR {res['mrr']} · 관련 판정 정밀도 {res['related_precision']} · "
               f"다른 프로젝트 유입 {res['decoy_leaks']}건 · 미래 회의 유입 {res['future_leaks']}건")
    print(summary)
    print("\n".join(lines))
    for r in res["rows"]:
        print(f"  {r['case']}: terms={r['terms']} reason={r['reason']}")
    print("의미 검색 필요 사례 (참고):")
    for r in res["semantic"]:
        print(f"  {r['case']}: 기대 {r['expected']} → 관련 판정 {r['relevant'] or '없음'} {'✅' if r['found'] else '❌ 놓침'}")
