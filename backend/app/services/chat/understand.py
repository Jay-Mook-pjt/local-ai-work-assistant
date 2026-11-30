"""Question understanding by rules: which kind of records, which period, which projects.

Rules (not the LLM) decide this so the same question always reads the same records, and so a
question can never widen its own project scope through wording tricks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Project

# ---- intents ----------------------------------------------------------------------------------

ACTION = "ACTION_REQUEST"  # send / delete / change something → never done by the assistant
REPORT = "REPORT_DRAFT"
STATUS = "STATUS"
TASKS = "TASKS"
DECISIONS = "DECISIONS"
ISSUES = "ISSUES"
CHANGES = "SCHEDULE_CHANGES"
SEARCH = "SEARCH"
GENERAL = "GENERAL"  # general knowledge question, no work records involved

_RULES: list[tuple[str, re.Pattern]] = [
    (ACTION, re.compile(r"(메일|이메일).{0,12}(보내|발송|전송)|(보내|발송|전송)(해|하)\s*(줘|주세요|라)|"
                        r"(삭제|지워|없애)\s*(줘|주세요|해)|"
                        r"(완료|취소|보류|진행\s*중)(으로|로)?\s*(처리|변경|바꿔|표시)\s*(해|하)?\s*(줘|주세요)|"
                        r"(상태|담당자|마감일|기한)(을|를)?\s*.{0,10}(바꿔|변경해|수정해)\s*(줘|주세요)?|(승인|반려)\s*(해|하)\s*(줘|주세요)")),
    (REPORT, re.compile(r"보고(서)?.{0,6}(초안|작성|써|만들)|(주간|월간|업무)\s*보고")),
    (CHANGES, re.compile(r"(일정|마감|기한|날짜|스케줄)\S*\s*.{0,8}(변경|바뀐|바뀌|연기|미뤄|미룬|당겨|조정)|변경된\s*(일정|마감|기한)")),
    (TASKS, re.compile(r"(업무|할\s*일|작업|태스크|todo|액션\s*아이템)|(미완료|안\s*끝난|남은\s*일|밀린)", re.IGNORECASE)),
    (DECISIONS, re.compile(r"결정|합의|확정(된|한|했)")),
    (ISSUES, re.compile(r"이슈|문제점|리스크|위험|미결")),
    (STATUS, re.compile(r"진행\s*(상황|현황)|현황|진척|어떻게\s*(되|진행)|상태(를|가)?\s*(알려|요약|정리)|요약해|브리핑")),
]
_WORK_CUES = re.compile(r"회의|업무|프로젝트|결정|이슈|문서|자료|논의|담당|일정|마감|우리|지난|이번|최근|요구사항|찾아|언급|기록|보고")
_GENERAL_CUES = re.compile(r"(이란|란|이라는\s*건|은|는)\s*(무엇|뭐)|뭐야|무엇인가|무엇인지|설명해|정의|차이(가|는|점)|어떻게\s*하(는|나)|방법")


def intents(question: str) -> list[str]:
    """Kinds of records the question asks for, in rule order. ACTION alone short-circuits everything."""
    q = question.strip()
    found = [name for name, rx in _RULES if rx.search(q)]
    if ACTION in found:
        return [ACTION]
    if REPORT in found:
        return [REPORT]
    if STATUS in found:
        return [STATUS]
    if CHANGES in found:  # "일정 변경" also hits TASKS ("업무") by accident of wording
        found = [f for f in found if f != TASKS] if not re.search(r"업무|할\s*일", q) else found
    if found:
        return found
    if _GENERAL_CUES.search(q) and not _WORK_CUES.search(q):
        return [GENERAL]
    return [SEARCH]


# ---- period ------------------------------------------------------------------------------------


@dataclass
class Period:
    start: date | None
    end: date | None
    label: str
    last_meeting: bool = False  # "지난 회의" = the latest meeting of each project

    def as_dict(self) -> dict:
        return {"start": self.start.isoformat() if self.start else None, "end": self.end.isoformat() if self.end else None,
                "label": self.label, "last_meeting": self.last_meeting}


def _month(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return start, nxt - timedelta(days=1)


def period(question: str, today: date) -> Period:
    q = question
    monday = today - timedelta(days=today.weekday())
    last_meeting = bool(re.search(r"(지난|직전|마지막|최근)\s*회의", q))
    if m := re.search(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})\s*(?:~|부터|-)\s*(\d{4})[-.](\d{1,2})[-.](\d{1,2})", q):
        a, b = date(*map(int, m.group(1, 2, 3))), date(*map(int, m.group(4, 5, 6)))
        return Period(min(a, b), max(a, b), f"{min(a, b)} ~ {max(a, b)}", last_meeting)
    if "오늘" in q or "금일" in q:
        return Period(today, today, "오늘", last_meeting)
    if "어제" in q:
        d = today - timedelta(days=1)
        return Period(d, d, "어제", last_meeting)
    if re.search(r"이번\s*주|금주|이번주", q):
        return Period(monday, monday + timedelta(days=6), "이번 주", last_meeting)
    if re.search(r"지난\s*주|저번\s*주|전주", q):
        return Period(monday - timedelta(days=7), monday - timedelta(days=1), "지난주", last_meeting)
    if re.search(r"다음\s*주|차주", q):
        return Period(monday + timedelta(days=7), monday + timedelta(days=13), "다음 주", last_meeting)
    if re.search(r"이번\s*달|이달|금월", q):
        s, e = _month(today.year, today.month)
        return Period(s, e, "이번 달", last_meeting)
    if re.search(r"지난\s*달|저번\s*달|전월", q):
        y, mth = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
        s, e = _month(y, mth)
        return Period(s, e, "지난달", last_meeting)
    if m := re.search(r"(?<!\d)(1[0-2]|[1-9])\s*월(?!\s*\d+\s*일)", q):
        mth = int(m.group(1))
        y = today.year if mth <= today.month else today.year - 1  # "3월" in November = this year's March
        s, e = _month(y, mth)
        return Period(s, e, f"{y}년 {mth}월", last_meeting)
    if m := re.search(r"최근\s*(\d{1,3})\s*(일|주)", q):
        n = int(m.group(1)) * (7 if m.group(2) == "주" else 1)
        return Period(today - timedelta(days=n), today, f"최근 {m.group(1)}{m.group(2)}", last_meeting)
    if re.search(r"최근|요즘", q) and not last_meeting:
        return Period(today - timedelta(days=14), today, "최근 2주", last_meeting)
    return Period(None, None, "기간 지정 없음", last_meeting)


# ---- projects --------------------------------------------------------------------------------


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_·()\[\]]", "", s).lower()


def mentioned_projects(db: Session, question: str, allowed: set[str] | None = None) -> list[Project]:
    """Projects named in the question by code, full name, or a distinctive part of the name (≥ 3 chars).
    `allowed` (SI-K): only these project ids are considered (None = every project)."""
    q = _norm(question)
    out = []
    for p in db.scalars(select(Project).order_by(Project.name)):
        if allowed is not None and p.id not in allowed:
            continue
        names = {_norm(p.project_code), _norm(p.name)}
        names |= {_norm(w) for w in re.split(r"[\s/·,()]+", p.name) if len(_norm(w)) >= 3 and _norm(w) not in _GENERIC_NAME_PARTS}
        if any(n and len(n) >= 2 and n in q for n in names):
            out.append(p)
    return out


# Name parts too common to identify a project on their own ("테스트 자동화", "프로젝트" …).
_GENERIC_NAME_PARTS = {_norm(w) for w in "프로젝트 테스트 자동화 시스템 구축 개발 검증 운영 고도화 개선 사업 업무 관리 project test system".split()}


@dataclass
class Scope:
    projects: list[Project]
    how: str  # SESSION | MENTIONED | ALL | FOLLOW_UP
    note: str | None = None
    foreign_only: bool = False  # the question names only projects outside the session's fixed scope

    def as_dict(self) -> dict:
        return {"how": self.how, "projects": [{"id": p.id, "name": p.name, "code": p.project_code} for p in self.projects]}


def scope(db: Session, question: str, session_project_id: str | None, allowed: set[str] | None = None) -> Scope:
    """Session project wins (a fixed-scope conversation never reads other projects). Otherwise the
    projects named in the question; otherwise every non-archived project, kept apart per project.
    `allowed` (SI-K): the projects the asking user may see (None = ADMIN, every project); others are never read
    and a project the user may not see is treated as if it did not exist."""
    if session_project_id:
        p = db.get(Project, session_project_id)
        if p is not None and allowed is not None and p.id not in allowed:
            return Scope([], "SESSION", "이 대화의 프로젝트를 볼 권한이 없습니다.", foreign_only=True)
        if p is not None:
            mentioned = mentioned_projects(db, question, allowed)
            named = [x for x in mentioned if x.id != p.id]
            note = f"이 대화는 '{p.name}' 프로젝트로 범위가 정해져 있어 다른 프로젝트({', '.join(x.name for x in named)})는 찾지 않았습니다." if named else None
            return Scope([p], "SESSION", note, foreign_only=bool(named) and len(named) == len(mentioned))
    named = mentioned_projects(db, question, allowed)
    if named:
        return Scope(named, "MENTIONED")
    active = [p for p in db.scalars(select(Project).where(Project.status != "ARCHIVED").order_by(Project.name)) if allowed is None or p.id in allowed]
    return Scope(active, "ALL")


# ---- topic words for search ----------------------------------------------------------------------

_FILLER = re.compile(
    r"(알려|찾아|정리해|요약해|보여|말해|설명해|작성해|써|만들어)\s*(줘|주세요|주실래요|줄래)?|"
    r"무엇(인가요?|이야|인지)?|뭐(야|였지|였어|지)|있(어|나요?|었나|는지)|했(던|나|어)|하는|되나|인가요?|"
    r"이번\s*주|지난\s*주|이번\s*달|지난\s*달|지난달|최근|요즘|오늘|어제|\d+\s*월|"
    r"프로젝트|회의(에서|록)?|논의(했던|한|된)?|관련(된)?|좀|혹시"
)


def topic(question: str, projects: list[Project]) -> str:
    """The question minus request wording, period words and the project's own name."""
    t = question
    for p in projects:
        for n in (p.name, p.project_code):
            t = re.sub(re.escape(n), " ", t, flags=re.IGNORECASE)
    t = _FILLER.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip(" ?.!")


# Words that only say WHICH KIND of record is wanted; what is left is the topic ("반올림 관련 결정" → 반올림).
_INTENT_WORD = re.compile(r"^(업무|할일|작업|태스크|결정|합의|확정|이슈|문제|리스크|위험|미결|일정|마감|기한|날짜|스케줄|변경|바뀐|연기|진행|상황|현황|진척|"
                          r"완료|미완료|아직|남은|밀린|주요|정리|요약|알려|보고|초안|작성|담당|상태|않|있|없|별|전체|모든|무엇|뭐|어떤|어떻게|그중|지연)")


def topic_words(question: str, projects: list[Project]) -> list[str]:
    from app.services import history_search as hs  # noqa: PLC0415

    return [w for w in hs.words(topic(question, projects)) if not _INTENT_WORD.match(w)]
