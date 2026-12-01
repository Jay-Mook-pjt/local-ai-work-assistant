"""Report types. Sections are fixed per type so every draft and every export has the same shape."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Kind:
    label: str
    sections: tuple[tuple[str, str], ...]  # (key, title)
    scope: str  # MULTI (one, several or all projects) | SINGLE (exactly one project) | MEETING (one meeting) | PERSONAL (one person, PHASE 8)
    period: str  # day | week | month | none — default period when the user gives none
    needs_topic: bool = False
    si: bool = False  # SI-J: built from the SI records (requirements, change requests, deliverables, tests …)


KINDS: dict[str, Kind] = {
    "WEEKLY": Kind("주간업무보고", (("summary", "주요 진행 사항"), ("done", "완료 업무"), ("plan", "진행 중 업무 및 다음 주 계획"),
                                ("issues", "이슈 및 리스크"), ("decisions", "주요 결정사항")), "MULTI", "week"),
    "MONTHLY": Kind("월간업무보고", (("summary", "주요 진행 사항"), ("done", "완료 업무"), ("plan", "진행 중 업무 및 다음 달 계획"),
                                 ("issues", "이슈 및 리스크"), ("decisions", "주요 결정사항")), "MULTI", "month"),
    "PROJECT": Kind("프로젝트 진행 보고서", (("overview", "프로젝트 개요"), ("progress", "진행 현황"), ("decisions", "주요 결정사항"),
                                      ("tasks", "업무 현황"), ("issues", "이슈 및 리스크"), ("plan", "향후 계획")), "SINGLE", "none"),
    "MEETING": Kind("회의 결과 보고서", (("overview", "회의 개요"), ("discussion", "주요 논의 내용"), ("decisions", "결정사항"),
                                   ("actions", "후속 업무"), ("open", "미결 사항 및 다음 회의 확인 사항")), "MEETING", "none"),
    "TECH": Kind("기술 검토 보고서", (("background", "검토 배경"), ("content", "검토 내용"), ("result", "검토 결과 및 결정"),
                                  ("remaining", "남은 과제")), "SINGLE", "none", needs_topic=True),
    "ISSUE": Kind("프로젝트 이슈 보고서", (("summary", "이슈 현황 요약"), ("details", "주요 이슈 상세"), ("response", "대응 현황"),
                                     ("next", "향후 조치")), "SINGLE", "none"),
    "TASK_RESULT": Kind("업무 처리 결과 보고서", (("summary", "처리 결과 요약"), ("done", "완료 업무"), ("ongoing", "진행 중 업무"),
                                          ("delayed", "지연·보류 업무")), "MULTI", "week"),
    # ---- SI-J: SI project reports (one project; tables are exact DB values, the AI writes the narrative) ----
    "CHANGE": Kind("변경 요청 보고서", (("cr_summary", "변경 요청 현황 요약"), ("cr_details", "주요 변경 내용"), ("cr_impact", "영향 및 조치"),
                                   ("cr_next", "향후 계획")), "SINGLE", "none", si=True),
    "TEST": Kind("테스트 결과 보고서", (("test_summary", "테스트 개요"), ("test_result", "수행 결과"), ("test_defects", "결함 현황"),
                                   ("test_risk", "미검증 요구사항 및 잔여 위험"), ("test_next", "향후 조치")), "SINGLE", "none", si=True),
    "DELIVERABLE": Kind("산출물 현황 보고서", (("dl_summary", "산출물 현황 요약"), ("dl_status", "진행 현황"), ("dl_gaps", "누락·지연 산출물"),
                                          ("dl_next", "향후 계획")), "SINGLE", "none", si=True),
    "COMPLETION": Kind("완료 보고서", (("cp_overview", "프로젝트 개요"), ("cp_scope", "수행 범위 및 요구사항"), ("cp_schedule", "일정 실적"),
                                    ("cp_deliverables", "산출물"), ("cp_quality", "품질 (테스트·결함)"), ("cp_changes", "변경 이력"),
                                    ("cp_open", "잔여 이슈 및 인계 사항")), "SINGLE", "none", si=True),
    # ---- role-based workspace PHASE 8: one person's own report (scope PERSONAL; achievements only from that person's records) ----
    "DAILY_PERSONAL": Kind("일일 업무보고", (("p_done", "실적"), ("p_progress", "진행 중"), ("p_plan", "예정"), ("p_issues", "이슈 · 요청 사항")),
                           "PERSONAL", "day"),
    "WEEKLY_PERSONAL": Kind("주간 개인 업무보고", (("p_done", "실적"), ("p_progress", "진행 중"), ("p_plan", "다음 주 예정"), ("p_issues", "이슈 · 요청 사항")),
                            "PERSONAL", "week"),
}
SI_KINDS = tuple(k for k, v in KINDS.items() if v.si)
PERSONAL_KINDS = tuple(k for k, v in KINDS.items() if v.scope == "PERSONAL")


def default_period(kind: str, today: date) -> tuple[date | None, date | None]:
    k = KINDS[kind].period
    if k == "day":
        return today, today
    if k == "week":
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if k == "month":
        start = today.replace(day=1)
        nxt = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        return start, nxt - timedelta(days=1)
    return None, None
