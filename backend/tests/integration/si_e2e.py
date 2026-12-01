"""SI-M: closed-network end-to-end check of the SI project lifecycle across roles.

Expects an isolated stack (scripts/offline/run-offline-test.sh si_e2e starts one inside the no-network sandbox) and
drives it over HTTP like the people of one project would:

  admin: users · organization · approval policy → PM: project · phases · members
  → PL: requirements → approval (no self-approval) → WBS · dependencies · links → traceability matrix
  → change request (impact analysis, approval) → deliverable (version file, named approver)
  → TESTER: test cases · run · results → defect (assignee resolves, tester verifies, closes) → requirement VERIFIED
  → local LLM: report generation (TEST, COMPLETION) → finalize → DOCX → mail via the localhost SMTP relay
  → AI chat in project scope (member asks, outsider refused) → project close → admin backup · restore preview
  → permissions (customer-like MEMBER, outsider, TESTER) → DB read-back · audit trail → no outbound connection

Every user is created in the isolated database only. Run (from backend/), with the stack env:
  E2E_API=http://127.0.0.1:3000 E2E_USER=… E2E_PASSWORD=… OFFLINE_DATA_DIR=… .venv/bin/python -m tests.integration.si_e2e
"""

from __future__ import annotations

import io
import os
import secrets
import sys
import time
import zipfile
from pathlib import Path

import httpx

from tests.integration.e2e import API, Check, write_report

DATA = Path(os.environ.get("OFFLINE_DATA_DIR", "."))
MAILDIR = Path(os.environ.get("E2E_MAILDIR", DATA / "mailbox")) / "new"
PIDS = [int(p) for p in os.environ.get("OFFLINE_PIDS", "").split()]
HDR = {"X-Requested-With": "lawa"}
checks: list[Check] = []


def ok(area: str, name: str, cond: bool, detail: str = "") -> bool:
    checks.append(Check(area, name, bool(cond), detail))
    print(f"  {'✅' if cond else '❌'} {area} · {name}: {detail}", flush=True)
    return bool(cond)


def login(username: str, password: str) -> httpx.Client:
    c = httpx.Client(base_url=API, timeout=300, headers=HDR)
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    r.raise_for_status()
    return c


def must(r: httpx.Response, code: int = 200) -> dict:
    if r.status_code != code:
        raise AssertionError(f"{r.request.method} {r.request.url.path} → {r.status_code} (기대 {code}): {r.text[:300]}")
    return r.json() if r.content else {}


def wait(fn, cond, timeout: float = 900, every: float = 2.0):
    end = time.monotonic() + timeout
    while True:
        v = fn()
        if cond(v) or time.monotonic() > end:
            return v
        time.sleep(every)


def scenario() -> None:  # noqa: PLR0915 — one story, top to bottom
    admin = login(os.environ["E2E_USER"], os.environ["E2E_PASSWORD"])
    t0 = time.perf_counter()

    # ---- admin: organization, users, approval policy --------------------------------------------------------
    pol = must(admin.get("/api/admin/approval-policy"))["values"]
    must(admin.put("/api/admin/approval-policy", json={"no_self_approval": True}))
    pol2 = must(admin.get("/api/admin/approval-policy"))["values"]
    ok("관리", "승인 정책 변경 (본인 승인 금지 켜기)", pol2["no_self_approval"] is True and pol2["pl_can_approve_requirements"] == pol["pl_can_approve_requirements"],
       f"{pol} → {pol2}")
    org = must(admin.post("/api/admin/organizations", json={"name": "SI사업부"}), 201)
    pw = {}
    users = {}
    for name, role, disp in (("pm", "PM", "박PM"), ("pl", "PL", "이PL"), ("dev", "MEMBER", "김개발"), ("qa", "MEMBER", "최QA"),
                             ("cust", "MEMBER", "고객 정과장"), ("out", "MEMBER", "외부 인원")):
        pw[name] = secrets.token_urlsafe(16)
        u = must(admin.post("/api/admin/users", json={"username": f"si-{name}", "password": pw[name], "role": role, "display_name": disp,
                                                        "organization_id": org["id"]}), 201)
        users[name] = u["id"]
    ok("관리", "조직·사용자 6명 등록", len(users) == 6, ", ".join(users))
    c = {n: login(f"si-{n}", pw[n]) for n in users}
    r = c["pm"].get("/api/admin/users")
    ok("권한", "관리 API는 관리자만 (PM 거부)", r.status_code == 403, f"HTTP {r.status_code}")

    # ---- PM: project, phases, members ---------------------------------------------------------------------------
    p = must(c["pm"].post("/api/projects", json={"name": "보험 청약 시스템 구축", "project_code": "INS", "customer_name": "한빛생명",
                                                  "start_date": "2026-12-01", "end_date": "2027-05-31", "goal": "청약 처리 전산화"}), 201)
    pid = p["id"]
    phases = must(c["pm"].post(f"/api/projects/{pid}/phases/template"), 201)
    ok("프로젝트", "PM이 프로젝트·단계 생성", bool(phases), f"{p['project_code']} · 단계 {len(phases) if isinstance(phases, list) else '?'}개")
    for n, role in (("pl", "PL"), ("dev", "MEMBER"), ("qa", "TESTER"), ("cust", "MEMBER")):
        must(c["pm"].post(f"/api/projects/{pid}/members", json={"user_id": users[n], "project_role": role}), 201)
    mem = must(c["dev"].get(f"/api/projects/{pid}/members"))
    ok("프로젝트", "구성원 등록 (PM·PL·MEMBER·TESTER)", len(mem) >= 5, ", ".join(sorted({m.get('project_role', '?') for m in mem})))
    r = c["out"].get(f"/api/projects/{pid}")
    ok("권한", "구성원이 아니면 프로젝트가 보이지 않음", r.status_code == 404, f"HTTP {r.status_code}")
    ok("권한", "구성원이 아니면 목록에도 없음", pid not in {x["id"] for x in must(c["out"].get("/api/projects"))})

    # ---- requirements and approval ---------------------------------------------------------------------------
    reqs = []
    for title, crit in (("청약서 입력 화면", "필수 항목 누락 시 저장되지 않는다"), ("청약 심사 결과 조회", "심사 상태가 실시간으로 보인다"),
                        ("보험료 계산", "상품별 요율표로 계산한다")):
        reqs.append(must(c["pl"].post(f"/api/projects/{pid}/requirements", json={"title": title, "acceptance_criteria": crit, "priority": "HIGH"}), 201))
    ok("요구사항", "PL이 요구사항 3건 등록", [x.get("req_code") for x in reqs] == ["REQ-001", "REQ-002", "REQ-003"] or len(reqs) == 3,
       ", ".join(str(x.get("req_code")) for x in reqs))
    r = c["dev"].post(f"/api/projects/{pid}/requirements", json={"title": "개발자 작성"})
    ok("권한", "MEMBER는 요구사항 등록 불가", r.status_code == 403, f"HTTP {r.status_code}")
    approved = 0
    self_refused = None
    for x in reqs:
        must(c["pl"].post(f"/api/requirements/{x['id']}/transition", json={"to": "REVIEW"}))
        a = must(c["pl"].post(f"/api/requirements/{x['id']}/request-approval"), 201)["approval_id"]
        if self_refused is None:
            r = c["pl"].post(f"/api/approvals/{a}/approve")
            self_refused = r.status_code
        r = c["dev"].post(f"/api/approvals/{a}/approve")
        assert r.status_code == 403, r.text
        must(c["pm"].post(f"/api/approvals/{a}/approve"))
        approved += must(c["pm"].get(f"/api/requirements/{x['id']}"))["status"] == "APPROVED"
    ok("승인", "요청자 본인 승인 거부 (PL)", self_refused in (403, 409), f"HTTP {self_refused}")
    ok("승인", "MEMBER 승인 거부 · PM 승인 → APPROVED", approved == 3, f"{approved}/3")

    # ---- WBS, dependency, links, traceability ---------------------------------------------------------------
    w = []
    for i, (title, s, e) in enumerate((("화면 설계", "2026-12-01", "2026-12-20"), ("청약 화면 개발", "2026-12-21", "2027-01-31"),
                                       ("통합 테스트", "2027-02-01", "2027-02-28"))):
        w.append(must(c["pl"].post(f"/api/projects/{pid}/wbs", json={"title": title, "planned_start": s, "planned_end": e,
                                                                      "assignee_user_id": users["dev"], "position": i}), 201))
    must(c["pl"].post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": w[0]["id"], "successor_id": w[1]["id"]}), 201)
    must(c["pl"].post(f"/api/projects/{pid}/wbs-dependencies", json={"predecessor_id": w[1]["id"], "successor_id": w[2]["id"]}), 201)
    for rq, wb in ((reqs[0], w[0]), (reqs[0], w[1]), (reqs[1], w[1])):
        must(c["pl"].post(f"/api/projects/{pid}/links", json={"source_type": "WBS", "source_id": wb["id"], "relation_type": "IMPLEMENTS",
                                                               "target_type": "REQUIREMENT", "target_id": rq["id"]}), 201)
    tree = must(c["dev"].get(f"/api/projects/{pid}/wbs"))
    ok("WBS", "WBS 3건·선후행 2건·요구사항 연결 3건", len(tree.get("items", tree) if isinstance(tree, dict) else tree) >= 3)
    mx = must(c["dev"].get(f"/api/projects/{pid}/trace/matrix"))
    ok("추적성", "추적 매트릭스 조회", bool(mx), f"{len(mx.get('rows', []))}행" if isinstance(mx, dict) else "")
    r = c["dev"].patch(f"/api/wbs/{w[0]['id']}", json={"progress": 100, "status": "DONE"})
    ok("WBS", "담당 개발자가 진척 갱신", r.status_code == 200, f"HTTP {r.status_code}: {r.text[:120] if r.status_code != 200 else ''}")

    # ---- change request ----------------------------------------------------------------------------------------
    cr = must(c["pl"].post(f"/api/projects/{pid}/change-requests", json={
        "title": "청약서에 전자서명 추가", "cr_type": "SCOPE_ADD", "reason": "고객 요청 (12/10 회의)", "requester_name": "고객 정과장",
        "estimated_days": 5, "targets": [{"type": "REQUIREMENT", "id": reqs[0]["id"]}]}), 201)
    must(c["pl"].post(f"/api/change-requests/{cr['id']}/transition", json={"to": "SUBMITTED"}))
    an = must(c["pl"].post(f"/api/change-requests/{cr['id']}/analyze"))
    ok("변경", "변경 영향 분석 (연결된 WBS·후행 작업)", an.get("added", 0) >= 2, str({k: an.get(k) for k in ("added", "proposed")}))
    r = c["pl"].post(f"/api/change-requests/{cr['id']}/request-approval")
    ok("변경", "검토하지 않은 영향 제안이 있으면 승인 요청 불가", r.status_code == 409, f"HTTP {r.status_code}")
    ims = must(c["pl"].get(f"/api/change-requests/{cr['id']}"))["impacts"]
    for im in ims:
        must(c["pl"].patch(f"/api/change-impacts/{im['id']}", json={"status": "CONFIRMED", "description": "전자서명 화면·연계 추가"}))
    ok("변경", "PL이 영향 제안 확정", len(ims) >= 2, ", ".join(f"{i['target_type']}:{i['impact_kind']}" for i in ims))
    must(c["pl"].post(f"/api/change-requests/{cr['id']}/transition", json={"to": "REVIEW"}))
    a = must(c["pl"].post(f"/api/change-requests/{cr['id']}/request-approval"), 201)["approval_id"]
    must(c["pm"].post(f"/api/approvals/{a}/approve"))
    cr2 = must(c["pm"].get(f"/api/change-requests/{cr['id']}"))
    ok("변경", "변경 요청 PM 승인", cr2["status"] == "APPROVED", cr2["status"])
    r0 = must(c["pl"].get(f"/api/requirements/{reqs[0]['id']}"))
    ok("변경", "승인된 변경의 대상 요구사항은 새 버전으로 재검토", r0["status"] == "REVIEW", f"{r0['req_code']} {r0['status']} v{r0.get('current_version')}")

    # ---- deliverable with a named approver ---------------------------------------------------------------------
    types = must(c["pl"].get(f"/api/projects/{pid}/deliverable-types"))
    t_design = next(t for t in types if "설계" in t["name"])
    d = must(c["pl"].post(f"/api/projects/{pid}/deliverables", json={"title": "청약 화면 설계서", "type_id": t_design["id"], "due_date": "2026-12-20",
                                                                      "author_user_id": users["dev"], "approver_user_id": users["pm"]}), 201)
    v = c["dev"].post(f"/api/deliverables/{d['id']}/versions", files={"file": ("청약화면설계서_v1.txt", io.BytesIO("청약 화면 설계 v1".encode()), "text/plain")},
                      data={"note": "초안"})
    ok("산출물", "작성자가 버전 파일 등록", v.status_code == 201, f"HTTP {v.status_code} {v.text[:100] if v.status_code != 201 else ''}")
    for to in ("WRITING", "REVIEW"):
        c["dev"].post(f"/api/deliverables/{d['id']}/transition", json={"to": to})
    a = must(c["dev"].post(f"/api/deliverables/{d['id']}/request-approval"), 201)["approval_id"]
    r = c["pl"].post(f"/api/approvals/{a}/approve")
    ok("승인", "지정 승인자가 아니면 산출물 승인 불가 (PL)", r.status_code == 403, f"HTTP {r.status_code}")
    must(c["pm"].post(f"/api/approvals/{a}/approve"))
    ok("산출물", "지정 승인자(PM) 승인 → APPROVED", must(c["dev"].get(f"/api/deliverables/{d['id']}"))["status"] == "APPROVED")

    # ---- quality: cases, run, results, defect --------------------------------------------------------------------
    cases = [must(c["qa"].post(f"/api/projects/{pid}/test-cases", json={"title": f"{rq['title']} 확인", "requirement_ids": [rq["id"]],
                                                                         "expected": rq["acceptance_criteria"]}), 201) for rq in reqs[:2]]
    run = must(c["qa"].post(f"/api/projects/{pid}/test-runs", json={"name": "통합테스트 1차", "case_ids": [x["id"] for x in cases]}), 201)
    must(c["qa"].post(f"/api/test-runs/{run['id']}/transition", json={"to": "IN_PROGRESS"}))
    must(c["qa"].post(f"/api/test-runs/{run['id']}/results", json={"test_case_id": cases[0]["id"], "result": "PASS"}), 201)
    fail = must(c["qa"].post(f"/api/test-runs/{run['id']}/results", json={"test_case_id": cases[1]["id"], "result": "FAIL", "note": "심사 상태가 갱신되지 않음"}), 201)
    df = must(c["qa"].post(f"/api/projects/{pid}/defects", json={"title": "심사 상태 미갱신", "severity": "MAJOR", "found_in_result_id": fail["recorded"]["id"],
                                                                  "assignee_user_id": users["dev"]}), 201)
    go = lambda who, to, note=None: c[who].post(f"/api/defects/{df['id']}/transition", json={"to": to, "note": note})  # noqa: E731
    seq = [("dev", "OPEN", None, 403), ("qa", "OPEN", None, 200), ("cust", "IN_PROGRESS", None, 403), ("dev", "IN_PROGRESS", None, 200),
           ("dev", "RESOLVED", "상태 조회 주기 수정", 200), ("dev", "VERIFIED", None, 403), ("qa", "VERIFIED", None, 200), ("qa", "CLOSED", None, 200)]
    got = [go(w_, to, n).status_code for w_, to, n, _ in seq]
    ok("품질", "결함 흐름 (TESTER 분류 → 담당 개발자 해결 → TESTER 검증·종료)", got == [x[3] for x in seq], str(got))
    must(c["qa"].post(f"/api/test-runs/{run['id']}/results", json={"test_case_id": cases[1]["id"], "result": "PASS", "note": "재테스트"}), 201)
    must(c["qa"].post(f"/api/test-runs/{run['id']}/transition", json={"to": "DONE"}))
    q = must(c["pm"].get(f"/api/projects/{pid}/quality"))
    ok("품질", "품질 현황 (커버리지·통과율)", bool(q), str({k: q[k] for k in list(q)[:4]}) if isinstance(q, dict) else "")
    got = [c["pl"].post(f"/api/requirements/{reqs[1]['id']}/transition", json={"to": to}).status_code for to in ("IN_PROGRESS", "IMPLEMENTED", "VERIFIED")]
    ok("요구사항", "테스트 통과 후 요구사항 VERIFIED (근거 = 테스트 결과, 사유 입력 없이)", got == [200, 200, 200], str(got))

    # ---- local LLM: reports, finalize, DOCX, mail -------------------------------------------------------------
    reps = {}
    for kind in ("TEST", "COMPLETION"):
        t1 = time.perf_counter()
        rr = must(c["pm"].post("/api/reports", json={"kind": kind, "project_id": pid}), 202)
        rep = wait(lambda: must(c["pm"].get(f"/api/reports/{rr['id']}")), lambda x: x.get("generation") != "PENDING")
        reps[kind] = rep
        secs = rep.get("version") or {}
        ok("보고서", f"{kind} 보고서 생성 (로컬 LLM)", rep.get("generation") == "READY" and bool(secs.get("content")),
           f"{rep.get('generation')} {rep.get('generation_message') or ''} · {time.perf_counter() - t1:.0f}초 · 근거 {len(secs.get('sources') or [])}건")
    rid = reps["TEST"]["id"]
    r = c["dev"].post(f"/api/reports/{rid}/finalize")
    ok("권한", "MEMBER는 보고서 확정 불가", r.status_code == 403, f"HTTP {r.status_code}")
    fin = c["pm"].post(f"/api/reports/{rid}/finalize")
    ok("보고서", "PM이 보고서 확정", fin.status_code == 200, f"HTTP {fin.status_code} {fin.text[:120] if fin.status_code != 200 else ''}")
    x = c["pm"].get(f"/api/reports/{rid}/export")
    ok("문서", "보고서 DOCX 내보내기", x.status_code == 200 and zipfile.is_zipfile(io.BytesIO(x.content)), f"{len(x.content)} bytes")
    before = len(list(MAILDIR.iterdir())) if MAILDIR.exists() else 0
    src = {"kind": "REPORT", "report_id": rid}
    dr = must(c["dev"].post("/api/outbound/draft", json=src))
    body = src | {"to": ["customer@internal.test"], "cc": [], "subject": dr["subject"], "body": dr["body"], "attachments": [a["key"] for a in dr["attachments"]][:1]}
    pv = must(c["dev"].post("/api/outbound/preview", json=body))
    r = c["dev"].post("/api/outbound/send", json=body | {"content_hash": pv["content_hash"]})
    ok("메일", "확인 없이 발송 요청 → 거부", r.status_code in (400, 409, 422), f"HTTP {r.status_code}")
    r = c["out"].post("/api/outbound/send", json=body | {"content_hash": pv["content_hash"], "confirm": True})
    ok("권한", "구성원이 아니면 보고서 메일 발송 불가", r.status_code in (403, 404), f"HTTP {r.status_code}")
    s = c["dev"].post("/api/outbound/send", json=body | {"content_hash": pv["content_hash"], "confirm": True})
    after = len(list(MAILDIR.iterdir())) if MAILDIR.exists() else 0
    ok("메일", "구성원이 미리보기 후 발송 → 내부 SMTP 릴레이 수신", s.status_code == 200 and after == before + 1, f"HTTP {s.status_code}, 수신 {after - before}통")

    # ---- AI chat in the project scope -----------------------------------------------------------------------
    doc_text = ("청약 시스템 인터페이스 정의서\n\n1. 전자서명 연계\n전자서명은 한빛인증 모듈을 통해 처리하며, 서명 결과는 청약번호와 함께 심사 시스템에 전달한다.\n"
                "서명 유효시간은 10분이다.\n\n2. 심사 결과 조회\n심사 결과는 5분마다 배치로 갱신한다.\n")
    up = must(c["dev"].post(f"/api/projects/{pid}/documents", files={"file": ("인터페이스정의서.txt", io.BytesIO(doc_text.encode()), "text/plain")}), 201)
    kd = wait(lambda: must(c["dev"].get(f"/api/knowledge-documents/{up['id']}")), lambda x: bool(x.get("indexed_at")), timeout=300)
    time.sleep(5)  # the embedding job follows the text index
    ok("문서", "프로젝트 문서 등록·색인", kd.get("text_status") == "EXTRACTED" and kd.get("chunk_count", 0) >= 1, f"{kd.get('text_status')} · 조각 {kd.get('chunk_count', '?')}개")
    r = c["out"].get(f"/api/knowledge-documents/{up['id']}")
    ok("권한", "구성원이 아니면 프로젝트 문서가 보이지 않음", r.status_code == 404, f"HTTP {r.status_code}")

    def ask(who: str, q_: str) -> tuple[dict, float]:
        t1 = time.perf_counter()
        sess = must(c[who].post("/api/chat/sessions", json={"project_id": pid}), 201)
        must(c[who].post(f"/api/chat/sessions/{sess['id']}/messages", json={"content": q_}), 202)
        det = wait(lambda: must(c[who].get(f"/api/chat/sessions/{sess['id']}")), lambda d_: d_["messages"][-1]["status"] not in ("PENDING", "RUNNING"), timeout=600)
        return det["messages"][-1] | {"session_id": sess["id"]}, time.perf_counter() - t1

    last, secs_ = ask("dev", "인터페이스 정의서에서 전자서명 유효시간은 얼마야?")
    ok("AI", "프로젝트 문서 근거 AI 답변 (로컬 LLM)", last["status"] in ("DONE", "COMPLETED") and "10분" in last["content"] and bool(last.get("sources")),
       f"{last['status']} · {secs_:.0f}초 · 근거 {len(last.get('sources') or [])}건 · {last['content'][:80]!r}")
    sess = {"id": last["session_id"]}
    last2, secs_ = ask("dev", "이 프로젝트에서 승인된 변경 요청은 뭐야?")
    ok("AI", "근거가 없는 질문은 지어내지 않고 '확인 불가'", last2["content"].startswith("확인 불가"),
       f"{secs_:.0f}초 · 요구사항·변경·결함은 AI 질의 검색 대상이 아님 · {last2['content'][:60]!r}")
    r = c["out"].get(f"/api/chat/sessions/{sess['id']}")
    ok("권한", "남의 대화는 보이지 않음", r.status_code == 404, f"HTTP {r.status_code}")
    r = c["out"].post("/api/chat/sessions", json={"project_id": pid})
    ok("권한", "구성원이 아니면 그 프로젝트로 AI 질의 불가", r.status_code in (403, 404), f"HTTP {r.status_code}")

    # ---- close, backup ----------------------------------------------------------------------------------------
    r = c["pl"].post(f"/api/projects/{pid}/close", json={"note": "검수 완료"})
    ok("권한", "PL은 프로젝트 종료 불가", r.status_code == 403, f"HTTP {r.status_code}")
    r = c["pm"].post(f"/api/projects/{pid}/close", json={"note": "검수 완료"})
    ok("프로젝트", "PM이 프로젝트 종료", r.status_code == 200 and must(c["pm"].get(f"/api/projects/{pid}"))["status"] in ("CLOSED", "COMPLETED"),
       f"HTTP {r.status_code}")
    bk = admin.post("/api/admin/backups")
    ok("백업", "관리자 백업 (pg_dump)", bk.status_code in (200, 201), f"HTTP {bk.status_code} {bk.json().get('name', '') if bk.status_code < 300 else bk.text[:100]}")
    if bk.status_code < 300:
        pr = admin.get(f"/api/admin/backups/{bk.json()['name']}/preview")
        ok("백업", "복원 미리보기 (임시 DB 복원 후 건수 비교)", pr.status_code == 200, f"HTTP {pr.status_code}")

    # ---- read-back through the database itself ------------------------------------------------------------
    from tests.integration import testdb  # noqa: PLC0415 — read-only, the isolated DB only

    n = {t: testdb.rows(f"select count(*) from {t}")[0][0] for t in  # noqa: S608 — fixed table names
         ("requirements", "requirement_versions", "wbs_items", "traceability_links", "change_requests", "change_impacts", "deliverable_versions",
          "test_results", "defects", "reports", "approval_requests", "outbound_emails", "entity_history", "audit_logs")}
    acts = {r_[0] for r_ in testdb.rows("select distinct action from audit_logs")}
    ok("DB", f"{testdb.dialect()} 저장·조회", all(n.values()), str(n))
    ok("감사", "주요 행위 감사 기록", len(acts) >= 5, ", ".join(sorted(acts))[:300])
    ok("시간", "시나리오 전체", True, f"{time.perf_counter() - t0:.0f}초")
    for cl in (*c.values(), admin):
        cl.close()


def main() -> int:
    from tests.integration.offline_check import NetWatch  # noqa: PLC0415

    watch = NetWatch(PIDS)
    watch.start()
    try:
        scenario()
    except Exception as exc:  # noqa: BLE001 — recorded as a failed step, report still written
        ok("시나리오", "중단", False, f"{type(exc).__name__}: {exc}")
    watch.stop.set()
    watch.join()
    if PIDS:
        ok("네트워크", "샌드박스 프로세스의 외부 연결", not watch.seen, ", ".join(sorted(watch.seen)) or "0건")
    table = ["| 영역 | 항목 | 결과 | 상세 |", "|---|---|---|---|", *[f"| {k.area} | {k.name} | {'✅' if k.ok else '❌'} | {k.detail.replace('|', '/')} |" for k in checks]]
    sandbox = os.environ.get("SANDBOX", "0") == "1"
    path = write_report("E2E SI lifecycle" + (" offline" if sandbox else ""), [
        "## SI 프로젝트 전 과정 통합 테스트" + (" (sandbox-exec: 외부 네트워크·DNS 차단, localhost만 허용)" if sandbox else " (네트워크 차단 없음)"),
        f"DB: {os.environ.get('DATABASE_URL', '?').split(':')[0]} · 사용자 6명(관리자가 격리 DB에만 생성) · API {API}",
        "\n".join(table)])
    print(f"[si_e2e] {sum(k.ok for k in checks)}/{len(checks)} passed · report: {path}")
    return 0 if all(k.ok for k in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
