"""Project Intelligence (추가 지시서 PI-1~9).

    findings.py     continuity results → normalised rows (NEW / CONTINUED / COMPLETED / DELAYED /
                    CHANGED / CONFLICT / NEEDS_CONFIRMATION) + task mention history
    rules.py        rule checks after each analysis: assignee / schedule changes, repeated unfinished work,
                    repeated issues, decision changes and conflicts (origin RULE, information only)
    briefing.py     pre-meeting briefing (record sections + verified AI questions / agenda)
    fingerprint.py  a project's data fingerprint (what changed since the last analysis)
    engine.py       one entry point: normalised project snapshot (cached by fingerprint)

Rules kept from the earlier phases: numbers come from the DB, the LLM only writes sentences that are
checked against records; nothing here changes a task, decision or issue — changes stay proposals that
a person approves (app.services.memory_service).
"""

FINDING_TYPES = ("NEW", "CONTINUED", "COMPLETED", "DELAYED", "CHANGED", "CONFLICT", "NEEDS_CONFIRMATION")
ASPECT_LABEL = {"STATUS": "상태", "CONTENT": "내용", "ASSIGNEE": "담당자", "SCHEDULE": "일정", "MENTION": "반복 언급", "REQUIREMENT": "요구사항"}
ORIGIN_LABEL = {"ANALYSIS": "AI 분석(검증)", "RULE": "규칙", "MIGRATED": "이전 분석"}
FINDING_LABEL = {"NEW": "신규", "CONTINUED": "계속", "COMPLETED": "완료", "DELAYED": "지연", "CHANGED": "변경", "CONFLICT": "충돌",
                 "NEEDS_CONFIRMATION": "확인 필요"}
