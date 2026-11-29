"""SI-J: SI report kinds (change requests, tests, deliverables, completion), SI status tables on the existing project
reports, report templates (sections, guides, scope, permissions) and DOCX forms."""

import io
import zipfile
from datetime import date

import docx
import pytest

from app.models import ChangeImpact, Deliverable, Report, ReportTemplate
from app.services import llm_service
from app.services.report import generate, templates
from tests.history_eval import seed
from tests.test_reports import FakeReportLLM, run_jobs  # noqa: F401
from tests.test_reports import fake  # noqa: F401  (fixture)
from tests.test_si_access import uid, user_client
from tests.test_si_deliverable import seeded  # noqa: F401  (fixture)
from tests.test_si_quality import case, member, q, rec, run  # noqa: F401  (q is a fixture)


@pytest.fixture
def si(client, db, q, seeded):  # noqa: F811
    pid, (r1, r2, _) = q["pid"], q["R"]
    a = case(client, pid, "로그인 성공", [r1])
    t = run(client, pid, "통합테스트 1차", [a["id"]])
    res = rec(client, t["id"], a["id"], "FAIL", "오류").json()["recorded"]
    rec(client, t["id"], a["id"], "PASS")
    client.post(f"/api/projects/{pid}/defects", json={"title": "잔액 오류", "severity": "CRITICAL", "found_in_result_id": res["id"]})
    cr = client.post(f"/api/projects/{pid}/change-requests", json={"title": "이체 한도 변경", "reason": "고객 요청", "requester_name": "고객 PM",
                                                                  "targets": [{"type": "REQUIREMENT", "id": r2, "impact_kind": "MODIFY", "description": "한도 상향"}]})
    assert cr.status_code == 201, cr.text
    d = client.post(f"/api/projects/{pid}/deliverables", json={"title": "통합테스트 결과서", "type_id": seeded["TEST_RESULT"], "due_date": "2026-11-01"})
    assert d.status_code == 201, d.text
    return q | {"TC": a["id"], "RUN": t["id"], "CR": cr.json()["id"], "DL": d.json()["id"]}


def report(client, kind, pid, **kw):
    r = client.post("/api/reports", json={"kind": kind, "project_id": pid} | kw)
    assert r.status_code == 202, r.text
    run_jobs()
    return client.get(f"/api/reports/{r.json()['id']}").json()


def table(rep, title):
    return next(t for t in rep["version"]["content"]["tables"] if t["title"] == title)


def test_test_and_change_reports(client, db, si, fake):  # noqa: F811
    t = report(client, "TEST", si["pid"])
    c = t["version"]["content"]
    assert [s["key"] for s in c["sections"]] == ["test_summary", "test_result", "test_defects", "test_risk", "test_next"]
    assert "테스트 커버리지 33% (요구사항 1/3건), 테스트 통과 33% (1/3건)" in c["facts"]
    assert "결함 1건, 미해결 1건 (치명 1)" in c["facts"]
    assert table(t, "차수별 결과")["rows"] == [["통합테스트 1차", "시스템", "진행 중", "1", "1", "0", "0", "0", "100%"]]
    assert table(t, "결함 목록")["rows"][0][:4] == ["DF-001", "잔액 오류", "치명", "신규"]
    verify = table(t, "요구사항별 검증 상태")["rows"]
    assert verify[0][2:] == ["통과", "TC-001 통과"] and verify[1][2] == "테스트 없음"
    kinds = {s["kind"] for s in t["version"]["sources"]}
    assert kinds == {"TEST", "DEFECT"} and all(s["link"]["tab"] == "quality" for s in t["version"]["sources"])
    ch = report(client, "CHANGE", si["pid"])
    assert table(ch, "변경 요청 목록")["rows"] == [["CR-001", "이체 한도 변경", "범위 변경", "작성 중", "고객 PM", ch["version"]["content"]["tables"][0]["rows"][0][5], "1"]]
    assert table(ch, "확정된 영향")["rows"][0][0] == "CR-001" and table(ch, "확정된 영향")["rows"][0][3:] == ["수정", "한도 상향"]
    assert "변경 요청 1건 (작성 중 1)" in ch["version"]["content"]["facts"]
    # a period that holds no change request
    empty = report(client, "CHANGE", si["pid"], period_start="2020-01-01", period_end="2020-01-31")
    assert "변경 요청 0건 (기간 내)" in empty["version"]["content"]["facts"] and empty["version"]["sources"] == []


def test_deliverable_and_completion_reports(client, db, si, fake):  # noqa: F811
    d = report(client, "DELIVERABLE", si["pid"])
    rows = table(d, "누락·지연 산출물")["rows"]
    assert rows[0][0] == "지연" and rows[0][2] == "통합테스트 결과서" and "일 지남" in rows[0][3]
    cp = report(client, "COMPLETION", si["pid"])
    c = cp["version"]["content"]
    assert [s["key"] for s in c["sections"]][:3] == ["cp_overview", "cp_scope", "cp_schedule"] and len(c["sections"]) == 7
    facts = " / ".join(c["facts"])
    assert "요구사항 4건 (초안 1, 승인 3)" in facts and "테스트 커버리지 33%" in facts and "변경 요청 1건" in facts and "산출물 1건" in facts
    assert {s["kind"] for s in cp["version"]["sources"]} >= {"PROJECT", "REQUIREMENT", "DELIVERABLE", "TEST", "DEFECT", "CHANGE_REQUEST"}
    assert [t["title"] for t in c["tables"]][:2] == ["요구사항 상태", "산출물 목록"]
    # the AI never writes a table: the fake's [S99] is removed from the text, the tables stay exact
    assert all("[S99]" not in s["body"] for s in c["sections"])


def test_project_report_gets_si_tables_only_for_si_projects(client, db, si, fake):  # noqa: F811
    rep = report(client, "PROJECT", si["pid"])
    st = table(rep, next(t["title"] for t in rep["version"]["content"]["tables"] if t["title"].startswith("SI 관리 현황")))
    assert [r[0] for r in st["rows"]] == ["요구사항", "변경 요청", "산출물", "테스트·결함"]
    assert st["rows"][3][1] == "커버리지 33% · 통과 33% · 미해결 결함 1 (치명 1)"
    # a project without SI records gets exactly the earlier report (no extra table, same sections)
    data = seed(db)
    plain = report(client, "PROJECT", data["A"].id)
    assert not any(t["title"].startswith("SI 관리 현황") for t in plain["version"]["content"]["tables"])
    assert [s["key"] for s in plain["version"]["content"]["sections"]] == ["overview", "progress", "decisions", "tasks", "issues", "plan"]


def test_template_sections_guides_and_records_fallback(client, db, si, fake):  # noqa: F811
    pid = si["pid"]
    body = {"kind": "TEST", "name": "고객사 테스트 보고 양식", "project_id": pid,
            "sections": [{"key": "test_result", "title": "결과"}, {"key": "custom_1", "title": "고객 확인 요청", "guide": "고객이 확인할 항목을\n세 줄 이내로"},
                         {"key": "test_defects", "title": "결함"}]}
    tpl = client.post("/api/report-templates", json=body)
    assert tpl.status_code == 201, tpl.text
    tid = tpl.json()["id"]
    assert tpl.json()["sections"][1]["guide"] == "고객이 확인할 항목을 세 줄 이내로"  # one line
    rep = report(client, "TEST", pid, template_id=tid)
    assert rep["template_name"] == "고객사 테스트 보고 양식"
    assert [(s["key"], s["title"]) for s in rep["version"]["content"]["sections"]] == [("test_result", "결과"), ("custom_1", "고객 확인 요청"), ("test_defects", "결함")]
    user = fake.calls[-1]["user"]
    assert "- custom_1: 고객 확인 요청 (작성 지침: 고객이 확인할 항목을 세 줄 이내로)" in user and "test_summary" not in user
    # without the LLM: record lists, and the user's own section is left for them to write
    fake.error = llm_service.LLMError("down")
    rep2 = report(client, "TEST", pid, template_id=tid)
    bodies = {s["key"]: s["body"] for s in rep2["version"]["content"]["sections"]}
    assert rep2["version"]["origin"] == "RECORDS" and bodies["custom_1"] == generate.CUSTOM_RECORDS_TEXT and "DF-001" in bodies["test_defects"]
    # a template without guides gives the same prompt lines as the built-in sections
    plain = templates.sections_for(db, db.get(Report, rep["id"]))
    assert plain[0] == {"key": "test_result", "title": "결과", "guide": None}


@pytest.mark.parametrize(("sections", "msg"), [
    ([{"key": "summary", "title": "x"}], "없는 섹션"),
    ([{"key": "test_result", "title": "a"}, {"key": "test_result", "title": "b"}], "두 번"),
    ([{"key": "custom_1", "title": "추가"}], "작성 지침"),
    ([{"key": "custom_21", "title": "추가", "guide": "g"}], "없는 섹션"),
    ([{"key": "test_result", "title": "  "}], "제목"),
])
def test_template_validation(client, db, si, sections, msg):
    r = client.post("/api/report-templates", json={"kind": "TEST", "name": "x", "project_id": si["pid"], "sections": sections})
    assert r.status_code == 422 and msg in r.json()["detail"], r.text


def test_template_use_rules_and_permissions(client, db, si):
    pid = si["pid"]
    mk = lambda c, **kw: c.post("/api/report-templates", json={"kind": "TEST", "name": "T", "sections": [{"key": "test_result", "title": "결과"}]} | kw)  # noqa: E731
    common = mk(client)  # the test user is ADMIN
    assert common.status_code == 201 and common.json()["project_id"] is None
    mem = member(client, db, pid, "mem", "MEMBER")
    pl = member(client, db, pid, "pl", "PL")
    assert mk(mem, project_id=pid).status_code == 403
    assert mk(pl).status_code == 403  # common templates: admin only
    own = mk(pl, project_id=pid)
    assert own.status_code == 201
    assert mem.patch(f"/api/report-templates/{own.json()['id']}", json={"name": "바꿈"}).status_code == 403
    listed = mem.get("/api/report-templates", params={"kind": "TEST", "project_id": pid}).json()
    assert [x["builtin"] for x in listed] == [True, False, False] and listed[0]["id"] == "builtin:TEST"
    out = user_client(db, "outsider")
    assert out.get("/api/report-templates", params={"project_id": pid}).status_code == 404
    assert out.get(f"/api/report-templates/{own.json()['id']}").status_code == 404
    assert out.post("/api/reports", json={"kind": "TEST", "project_id": pid}).status_code == 404
    # using a template: same kind, same project, active
    other = client.post("/api/projects", json={"name": "다른", "project_code": "OTR"}).json()["id"]
    assert client.post("/api/reports", json={"kind": "TEST", "project_id": other, "template_id": own.json()["id"]}).status_code == 422
    assert client.post("/api/reports", json={"kind": "CHANGE", "project_id": pid, "template_id": own.json()["id"]}).status_code == 422
    assert pl.patch(f"/api/report-templates/{own.json()['id']}", json={"active": False}).status_code == 200
    assert client.post("/api/reports", json={"kind": "TEST", "project_id": pid, "template_id": own.json()["id"]}).status_code == 409
    assert db.get(ReportTemplate, own.json()["id"]) is not None  # switched off, not deleted
    assert uid(db, "pl")


def _form(header: str, extra: dict | None = None) -> bytes:
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = header
    d.add_paragraph("양식 안내 문구 (지워져야 함)")
    buf = io.BytesIO()
    d.save(buf)
    if not extra:
        return buf.getvalue()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as zin, zipfile.ZipFile(out, "w") as zout:
        for i in zin.infolist():
            zout.writestr(i, zin.read(i.filename))
        for k, v in extra.items():
            zout.writestr(k, v)
    return out.getvalue()


def test_docx_form_upload_checks_and_export(client, db, si, fake):  # noqa: F811
    pid = si["pid"]
    tid = client.post("/api/report-templates", json={"kind": "TEST", "name": "양식", "project_id": pid,
                                                     "sections": [{"key": "test_result", "title": "결과"}]}).json()["id"]
    up = lambda data, name: client.post(f"/api/report-templates/{tid}/docx", files={"file": (name, io.BytesIO(data), "application/octet-stream")})  # noqa: E731
    r0 = up(b"plain text", "form.docx")
    assert r0.status_code == 422 and r0.json()["detail"] == "DOCX 파일이 아닙니다."
    assert up(_form("x"), "form.doc").status_code == 422
    assert up(_form("x", {"word/vbaProject.bin": b"macro"}), "form.docx").status_code == 422
    assert up(b"PK\x03\x04broken", "form.docx").status_code == 422
    r = up(_form("고객사 양식 머리글"), "../../고객 양식.docx")
    assert r.status_code == 200 and r.json()["docx_filename"] == "고객 양식.docx"
    t = db.get(ReportTemplate, tid)
    db.refresh(t)
    assert t.docx_path.startswith("report_templates/") and ".." not in t.docx_path
    rep = report(client, "TEST", pid, template_id=tid)
    out = docx.Document(io.BytesIO(client.get(f"/api/reports/{rep['id']}/export").content))
    assert out.sections[0].header.paragraphs[0].text == "고객사 양식 머리글"
    texts = [p.text for p in out.paragraphs]
    assert rep["title"] in texts and "양식 안내 문구 (지워져야 함)" not in texts and "결과" in texts
    assert client.get(f"/api/report-templates/{tid}/docx").content[:2] == b"PK"
    # a form changed on disk is not used
    path = templates.docx_file(t)
    path.write_bytes(_form("바뀐 머리글"))
    plain = docx.Document(io.BytesIO(client.get(f"/api/reports/{rep['id']}/export").content))
    assert plain.sections[0].header.paragraphs[0].text != "바뀐 머리글"
    # clearing the form: the next export is the plain document again
    assert client.delete(f"/api/report-templates/{tid}/docx").json()["docx_filename"] is None
    assert docx.Document(io.BytesIO(client.get(f"/api/reports/{rep['id']}/export").content)).sections[0].header.paragraphs[0].text == ""
    assert path.exists()  # the stored file is kept


def test_report_with_unknown_template_and_deliverable_model(client, db, si):
    assert client.post("/api/reports", json={"kind": "TEST", "project_id": si["pid"], "template_id": "0" * 32}).status_code == 404
    assert db.get(Deliverable, si["DL"]).due_date == date(2026, 11, 1)


def test_change_report_lists_only_confirmed_impacts_and_open_defects_first(client, db, si, fake):  # noqa: F811
    pid = si["pid"]
    db.add(ChangeImpact(change_request_id=si["CR"], target_type="REQUIREMENT", target_id=si["R"][0], impact_kind="RETEST", origin="RULE", status="PROPOSED"))
    db.commit()
    ch = report(client, "CHANGE", pid)
    assert [r[3] for r in table(ch, "확정된 영향")["rows"]] == ["수정"]  # the proposed re-test is not listed
    df1 = client.get(f"/api/projects/{pid}/defects").json()[0]["id"]
    client.post(f"/api/defects/{df1}/transition", json={"to": "REJECTED", "note": "사양"})
    client.post(f"/api/projects/{pid}/defects", json={"title": "표시 오류", "severity": "MINOR"})
    t = report(client, "TEST", pid)
    assert [r[0] for r in table(t, "결함 목록")["rows"]] == ["DF-002", "DF-001"]  # open ones first
    assert "결함 2건, 미해결 1건 (경미 1)" in t["version"]["content"]["facts"]
