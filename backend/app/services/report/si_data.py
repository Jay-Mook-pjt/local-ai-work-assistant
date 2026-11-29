"""SI-J: report data from the SI records — change requests, deliverables, tests and defects, the WBS, requirements.

Same rule as the other reports: the AI writes section text from numbered records [S#]; every table cell and every
number in the header facts comes straight from the database (the same services the project screens use).
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ChangeRequest, Defect, Deliverable, Project, Requirement, TestCase, WbsItem
from app.services.chat.retrieval import Source, _clip
from app.services.report.data import Table, _issues, _in
from app.services.si import change, deliverable, quality, requirement, wbs


def _link(pr: Project, tab: str) -> dict:
    return {"type": "project", "project_id": pr.id, "tab": tab}


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{round(v * 100)}%"


def _local_day(iso: str) -> str:
    """A stored (UTC) timestamp as the local calendar day."""
    return datetime.fromisoformat(iso).astimezone().date().isoformat()


def _d(s: str | None) -> str:
    return (s or "")[:10] or "-"


# ---- building blocks (each returns sources, tables, facts) -------------------------------------------------------


def _requirements(db: Session, pr: Project) -> tuple[list[Source], list[Table], list[str]]:
    rows = requirement.list_for(db, [pr.id])
    if not rows:
        return [], [], []
    by = Counter(r["status"] for r in rows)
    counted = [r for r in rows if r["status"] in quality.REQ_COUNTED]
    fact = f"요구사항 {len(rows)}건 (" + ", ".join(f"{requirement.STATUS_LABEL[s]} {by[s]}" for s in requirement.STATUSES if by[s]) + ")"
    src = [Source("REQUIREMENT", pr.id, pr.name, f"요구사항 {r['req_code']}: {r['title']}",
                  _clip(f"상태 {r['status_label']} · 분류 {r['category_label']} · v{r['current_version']}" + (f" · {r['description']}" if r["description"] else ""), 300),
                  None, _link(pr, "requirements")) for r in counted[:10]]
    table = Table("요구사항 상태", ["상태", "건수"], [[requirement.STATUS_LABEL[s], str(by[s])] for s in requirement.STATUSES if by[s]])
    return src, [table], [fact]


def _changes(db: Session, pr: Project, start: date | None, end: date | None, *, detail: bool) -> tuple[list[Source], list[Table], list[str]]:
    rows = [c for c in change.list_for(db, [pr.id]) if not (start or end) or _in(date.fromisoformat(c["requested_at"]) if c["requested_at"] else None, start, end)]
    if not rows:
        return [], [], ["변경 요청 0건" + (" (기간 내)" if start or end else "")]
    rows.sort(key=lambda c: c["cr_no"])
    by = Counter(c["status"] for c in rows)
    fact = f"변경 요청 {len(rows)}건 (" + ", ".join(f"{change.STATUS_LABEL[s]} {by[s]}" for s in change.STATUS_LABEL if by[s]) + ")"
    src, impact_rows = [], []
    for c in rows[:12]:
        bits = [f"유형 {c['type_label']}", f"상태 {c['status_label']}", f"요청자 {c['requester_name'] or '-'}", f"요청일 {_d(c['requested_at'])}"]
        if c["reason"]:
            bits.append(f"사유 {c['reason']}")
        if c["before_text"] or c["after_text"]:
            bits.append(f"변경 전 '{c['before_text'] or '-'}' → 변경 후 '{c['after_text'] or '-'}'")
        if c["decision_note"]:
            bits.append(f"결정 메모 {c['decision_note']}")
        src.append(Source("CHANGE_REQUEST", pr.id, pr.name, f"변경 요청 {c['cr_code']}: {c['title']}", _clip(" · ".join(bits), 450),
                          _d(c["requested_at"]) if c["requested_at"] else None, _link(pr, "changes")))
        if detail:
            cr = db.get(ChangeRequest, c["id"])
            for i in change.impacts_out(db, cr):
                if i["status"] == "CONFIRMED":
                    impact_rows.append([c["cr_code"], i["type_label"], i["label"], i["impact_label"], i["description"] or "-"])
    tables = [Table("변경 요청 목록", ["번호", "제목", "유형", "상태", "요청자", "요청일", "확정 영향"],
                    [[c["cr_code"], c["title"], c["type_label"], c["status_label"], c["requester_name"] or "-", _d(c["requested_at"]),
                      str(c["impacts"].get("CONFIRMED", 0))] for c in rows])]
    if impact_rows:
        tables.append(Table("확정된 영향", ["변경 요청", "대상 종류", "대상", "영향", "내용"], impact_rows))
    return src, tables, [fact]


def _deliverables(db: Session, pr: Project, today: date) -> tuple[list[Source], list[Table], list[str]]:
    g = deliverable.gaps(db, pr.id, today)
    rows = deliverable.list_for(db, [pr.id], today=today)
    if not rows and not g["missing"]:
        return [], [], []
    fact = f"산출물 {g['total']}건, 필수 산출물 승인·제출 {g['required_done']}/{g['required_total']}, 누락 {len(g['missing'])}건, 제출 예정일 지남 {len(g['overdue'])}건"
    src = [Source("DELIVERABLE", pr.id, pr.name, f"산출물: {d['title']} ({d['type_name']})",
                  _clip(f"상태 {d['status_label']} · v{d['current_version']} · 제출 예정 {d['due_date'] or '-'}" + (f" · {d['days_overdue']}일 지남" if d["overdue"] else "")
                        + (f" · {d['submitted_at']} 제출" if d["submitted_at"] else ""), 300), d["due_date"], _link(pr, "deliverables")) for d in rows[:12]]
    src += [Source("DELIVERABLE", pr.id, pr.name, f"누락 산출물: {m['type_name']}", _clip(m["reason"], 300), None, _link(pr, "deliverables")) for m in g["missing"]]
    tables = [Table("산출물 목록", ["유형", "산출물", "단계", "작성자", "제출 예정", "버전", "상태"],
                    [[d["type_name"] + (" (필수)" if d["required"] else ""), d["title"], d["phase"] or "-", d["author"] or "-", d["due_date"] or "-",
                      f"v{d['current_version']}" if d["current_version"] else "-", d["status_label"] + (f" · {d['days_overdue']}일 지남" if d["overdue"] else "")]
                     for d in rows])]
    gaps = [["누락", m["type_name"], m["phase"], m["reason"]] for m in g["missing"]] + \
           [["지연", o["type_name"], o["title"], f"제출 예정일 {o['due_date']}보다 {o['days_overdue']}일 지남 · {o['status_label']}"] for o in g["overdue"]]
    if gaps:
        tables.append(Table("누락·지연 산출물", ["구분", "유형", "단계·산출물", "내용"], gaps))
    return src, tables, [fact]


def _quality(db: Session, pr: Project) -> tuple[list[Source], list[Table], list[str]]:
    s = quality.summary(db, pr.id)
    has_tests = s["cases"]["active"] or s["runs"] or s["defects"]["total"]
    if not has_tests:
        return [], [], ["테스트 케이스·결함 기록 없음"]
    rq, dfx = s["requirements"], s["defects"]
    facts = [f"테스트 커버리지 {_pct(rq['coverage'])} (요구사항 {rq['with_test']}/{rq['counted']}건), 테스트 통과 {_pct(rq['pass_rate'])} ({rq['passed']}/{rq['counted']}건)",
             f"테스트 케이스 {s['cases']['active']}건 (최근 결과 통과 {s['cases']['by_latest']['PASS']}, 실패 {s['cases']['by_latest']['FAIL']}, "
             f"차단 {s['cases']['by_latest']['BLOCKED']}, 실행 전 {s['cases']['by_latest']['NONE']})",
             f"결함 {dfx['total']}건, 미해결 {dfx['open']}건 (" + ", ".join(f"{quality.SEVERITY_LABEL[k]} {v}" for k, v in dfx["open_by_severity"].items() if v) + ")"
             if dfx["open"] else f"결함 {dfx['total']}건, 미해결 0건"]
    src = []
    for r in s["runs"]:
        c = r["counts"]
        src.append(Source("TEST", pr.id, pr.name, f"테스트 차수: {r['name']}",
                          _clip(f"{r['test_level_label']} · 상태 {r['status_label']} · 케이스 {c['total']} · 통과 {c['PASS']} · 실패 {c['FAIL']} · 차단 {c['BLOCKED']} · 미실행 {c['NOT_RUN']}"
                                + (f" · 기간 {r['planned_start']} ~ {r['planned_end']}" if r["planned_start"] else ""), 300), r["planned_start"], _link(pr, "quality")))
    for u in s["unverified"][:10]:
        src.append(Source("TEST", pr.id, pr.name, f"미검증 요구사항 {u['req_code']}: {u['title']}",
                          _clip(f"테스트 상태 {u['state_label']}" + (" · " + ", ".join(f"{c['tc_code']} {c['latest_result_label']}" for c in u["cases"]) if u["cases"] else ""), 300),
                          None, _link(pr, "quality")))
    defects = quality.list_defects(db, [pr.id])
    defects.sort(key=lambda d: (not d["open"], quality.SEVERITIES.index(d["severity"]), d["df_no"]))
    for d in defects[:12]:
        src.append(Source("DEFECT", pr.id, pr.name, f"결함 {d['df_code']}: {d['title']}",
                          _clip(f"심각도 {d['severity_label']} · 상태 {d['status_label']}" + (f" · 재발생 {d['reopen_count']}회" if d["reopen_count"] else "")
                                + (f" · 발견 {d['found_in']['tc_code']} ({d['found_in']['run_name']})" if d["found_in"] else "")
                                + (f" · 조치 {d['resolution']}" if d["resolution"] else ""), 300), _local_day(d["created_at"]), _link(pr, "quality")))
    tables = []
    if s["runs"]:
        tables.append(Table("차수별 결과", ["차수", "단계", "상태", "케이스", "통과", "실패", "차단", "미실행", "수행률"],
                            [[r["name"], r["test_level_label"], r["status_label"], str(r["counts"]["total"]), str(r["counts"]["PASS"]), str(r["counts"]["FAIL"]),
                              str(r["counts"]["BLOCKED"]), str(r["counts"]["NOT_RUN"]), _pct(r["executed_rate"])] for r in s["runs"]]))
    reqs = quality.requirement_tests(db, pr.id)
    counted = [r for r in requirement.list_for(db, [pr.id]) if r["status"] in quality.REQ_COUNTED]
    if counted:
        tables.append(Table("요구사항별 검증 상태", ["요구사항", "상태", "테스트 상태", "검증 테스트"],
                            [[f"{r['req_code']} {r['title']}", r["status_label"], (reqs.get(r["id"]) or {}).get("state_label", quality.REQ_STATE_LABEL["NO_TEST"]),
                              ", ".join(f"{c['tc_code']} {c['latest_result_label']}" for c in (reqs.get(r["id"]) or {}).get("cases", [])) or "-"] for r in counted]))
    if defects:
        tables.append(Table("결함 목록", ["번호", "결함", "심각도", "상태", "담당", "발견"],
                            [[d["df_code"], d["title"], d["severity_label"], d["status_label"] + (f" (재발생 {d['reopen_count']})" if d["reopen_count"] else ""),
                              d["assignee"] or "-", f"{d['found_in']['tc_code']} · {d['found_in']['run_name']}" if d["found_in"] else "-"] for d in defects]))
    return src, tables, facts


def _schedule(db: Session, pr: Project, today: date) -> tuple[list[Source], list[Table], list[str]]:
    if not db.scalar(select(func.count()).select_from(WbsItem).where(WbsItem.project_id == pr.id, WbsItem.deleted_at.is_(None))):
        return [], [], []
    v = wbs.view(db, pr.id, today)
    s = v["summary"]
    late = s["overdue"] + s["behind"]
    fact = (f"WBS 작업 {s['tasks']}건, 완료 {s['done']}건, 진척률 {s['progress'] if s['progress'] is not None else '-'}%, 지연 {late}건"
            + (f", 계획 {s['planned_start']} ~ {s['planned_end']}" if s["planned_start"] else "") + (f", 예상 종료 {s['expected_end']}" if s["expected_end"] else "")
            + (f", 프로젝트 종료일보다 {s['project_slip_days']}일 늦어질 예상" if s["project_slip_days"] else ""))
    items = [i for i in v["items"] if i["depth"] == 0]
    src = [Source("WBS", pr.id, pr.name, f"WBS: {i['code']} {i['title']}",
                  _clip(f"상태 {i['status_label']} · 진척 {i['progress']}% · 계획 {i['planned_start'] or '?'} ~ {i['planned_end'] or '?'}"
                        + (f" · 실적 종료 {i['actual_end']}" if i.get("actual_end") else "") + (f" · {i['delay'].get('label', '')}" if i.get("delay") else ""), 300),
                  i["planned_end"], _link(pr, "wbs")) for i in items[:10]]
    src += [Source("WBS", pr.id, pr.name, f"지연 작업: {i['code']} {i['title']}", _clip(i["delay"].get("label", "지연"), 300), i["planned_end"], _link(pr, "wbs"))
            for i in v["items"] if i.get("delay") and not i["is_summary"]][:8]
    table = Table("WBS 일정 실적 (최상위)", ["WBS", "작업", "계획 시작", "계획 종료", "실적 종료", "진척", "상태"],
                  [[i["code"], i["title"], i["planned_start"] or "-", i["planned_end"] or "-", i.get("actual_end") or "-", f"{i['progress']}%",
                    i["status_label"] + (f" · {i['delay'].get('label', '')}" if i.get("delay") else "")] for i in items])
    return src, [table], [fact]


# ---- per kind ---------------------------------------------------------------------------------------------------


def gather(db: Session, kind: str, pr: Project, start: date | None, end: date | None, today: date) -> tuple[list[Source], list[Table], list[str]]:
    """Sources, tables and fact lines for one SI report kind on one project."""
    parts: list[tuple[list[Source], list[Table], list[str]]] = []
    if kind == "CHANGE":
        parts = [_changes(db, pr, start, end, detail=True)]
    elif kind == "TEST":
        parts = [_quality(db, pr)]
    elif kind == "DELIVERABLE":
        parts = [_deliverables(db, pr, today)]
    elif kind == "COMPLETION":
        bits = [f"상태 {pr.status}"] + ([f"목표 {pr.goal}"] if pr.goal else []) + ([f"고객 {pr.customer_name}"] if pr.customer_name else []) \
            + ([f"PM {pr.manager}"] if pr.manager else []) + ([f"기간 {pr.start_date or '?'} ~ {pr.end_date or '?'}"] if pr.start_date or pr.end_date else []) \
            + ([f"범위 {pr.scope}"] if getattr(pr, "scope", None) else []) + ([f"종료 메모 {pr.closing_note}"] if getattr(pr, "closing_note", None) else [])
        head = ([Source("PROJECT", pr.id, pr.name, f"프로젝트: {pr.name} ({pr.project_code})", _clip(" · ".join(bits), 450), None, {"type": "project", "project_id": pr.id})], [], [])
        issues = _issues(db, pr, None, None, 8)
        parts = [head, _requirements(db, pr), _schedule(db, pr, today), _deliverables(db, pr, today), _quality(db, pr),
                 _changes(db, pr, None, None, detail=False), (issues, [], [])]
    src, tables, facts = [], [], []
    for s, t, f in parts:
        src += s
        tables += t
        facts += f
    return src, tables, facts


def status_tables(db: Session, pr: Project, today: date) -> list[Table]:
    """SI-J: extra exact tables for the project / weekly / monthly reports of a project that keeps SI records.
    Nothing is added for a project without them, and the AI text is unchanged (tables only)."""
    has = lambda m: db.scalar(select(func.count()).select_from(m).where(m.project_id == pr.id, m.deleted_at.is_(None)))  # noqa: E731
    if not any(has(m) for m in (WbsItem, Requirement, ChangeRequest, Deliverable, TestCase, Defect)):
        return []
    rows: list[list[str]] = []
    if has(WbsItem):
        s = wbs.view(db, pr.id, today)["summary"]
        rows.append(["WBS 일정", f"진척률 {s['progress'] if s['progress'] is not None else '-'}% · 완료 {s['done']}/{s['tasks']} · 지연 {s['overdue'] + s['behind']}"
                     + (f" · 종료 {s['project_slip_days']}일 늦어질 예상" if s["project_slip_days"] else "")])
    if has(Requirement):
        by = Counter(r["status"] for r in requirement.list_for(db, [pr.id]))
        rows.append(["요구사항", " · ".join(f"{requirement.STATUS_LABEL[s]} {by[s]}" for s in requirement.STATUSES if by[s])])
    if has(ChangeRequest):
        by = Counter(c["status"] for c in change.list_for(db, [pr.id]))
        rows.append(["변경 요청", " · ".join(f"{change.STATUS_LABEL[s]} {by[s]}" for s in change.STATUS_LABEL if by[s])])
    if has(Deliverable):
        g = deliverable.gaps(db, pr.id, today)
        rows.append(["산출물", f"필수 승인·제출 {g['required_done']}/{g['required_total']} · 누락 {len(g['missing'])} · 지연 {len(g['overdue'])}"])
    if has(TestCase) or has(Defect):
        q = quality.summary(db, pr.id)
        rows.append(["테스트·결함", f"커버리지 {_pct(q['requirements']['coverage'])} · 통과 {_pct(q['requirements']['pass_rate'])} · 미해결 결함 {q['defects']['open']}"
                     + (f" (치명 {q['defects']['open_by_severity']['CRITICAL']})" if q["defects"]["open_by_severity"]["CRITICAL"] else "")])
    return [Table(f"SI 관리 현황 — {pr.name} ({today.isoformat()} 기준)", ["구분", "현황"], rows)] if rows else []
