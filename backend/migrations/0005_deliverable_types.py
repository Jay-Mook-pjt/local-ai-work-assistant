"""SI-F: the common deliverable types (directive §3 MODULE 07 examples).

Insert-only and idempotent: each type has a fixed id derived from its code, so running it again (or on a
database that already has them) inserts nothing. Users may switch types off or add project types later;
those rows are never touched here.
"""

import hashlib
from datetime import UTC, datetime

VERSION = 5
NAME = "common deliverable types (13)"

# code, name, usual phase (matched by name with the project's phases), required by default
TYPES = (
    ("PROJECT_PLAN", "프로젝트 계획서", "착수", True),
    ("REQUIREMENTS_SPEC", "요구사항 정의서", "분석", True),
    ("BUSINESS_ANALYSIS", "업무 분석서", "분석", False),
    ("FUNCTIONAL_DESIGN", "기능 설계서", "설계", True),
    ("PROGRAM_DESIGN", "프로그램 설계서", "설계", False),
    ("TEST_PLAN", "테스트 계획서", "테스트", True),
    ("TEST_CASES", "테스트 케이스", "테스트", True),
    ("TEST_RESULT", "테스트 결과서", "테스트", True),
    ("DEFECT_REPORT", "결함 보고서", "테스트", False),
    ("WEEKLY_REPORT", "주간업무보고", None, False),
    ("MONTHLY_REPORT", "월간업무보고", None, False),
    ("COMPLETION_REPORT", "완료보고서", "종료", True),
    ("OPERATION_MANUAL", "운영 매뉴얼", "이행", True),
)


def type_id(code: str) -> str:
    return hashlib.sha1(f"deliverable-type:{code}".encode()).hexdigest()[:32]


def upgrade(conn) -> None:
    tables = {r[0] for r in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "deliverable_types" not in tables:
        return
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    for seq, (code, name, phase, required) in enumerate(TYPES, start=1):
        conn.exec_driver_sql(
            "INSERT OR IGNORE INTO deliverable_types (id, project_id, code, name, default_phase, required_default, seq, active, created_at) "
            "VALUES (?, NULL, ?, ?, ?, ?, ?, 1, ?)",
            (type_id(code), code, name, phase, 1 if required else 0, seq, now),
        )
