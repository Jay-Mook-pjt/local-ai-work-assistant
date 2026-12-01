"""Role-based workspace PHASE 8: personal work reports (daily / weekly).

Achievements only from the person's own records of the period; only the owner writes; PM / PL read a submitted one and
may quote it (single-project reports only) in their project report."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.ai import registry
from app.core import access
from app.models import Defect, Report, WbsItem
from tests.test_reports import STATS, run_jobs
from tests.test_si_access import uid, user_client

TODAY = date.today()
ALL = frozenset(access.PROJECT_ROLES)


class FakeLLM:
    """Writes each section from the records the prompt gives: 실적 cites one [실적] record and (wrongly) one [예정] record."""

    name = "fake"

    def __init__(self):
        self.calls: list[dict] = []

    def chat_json(self, *, system, user, schema, model=None, purpose=""):
        self.calls.append({"user": user, "purpose": purpose})
        refs = {tag: re.findall(rf"\[(S\d+)\] \(프로젝트: [^)]*\) \[{tag}\]", user) for tag in ("실적", "진행 중", "예정", "이슈")}
        keys = [ln[2:].split(":")[0] for ln in user.splitlines() if ln.startswith("- ") and ":" in ln and ln[2:].split(":")[0].isidentifier()]
        body = {}
        for k in keys:
            if k == "p_done":
                lines = [f"- 실적 {r} 반영 [{r}]" for r in refs["실적"][:3]] + [f"- 예정 업무를 실적처럼 씀 [{r}]" for r in refs["예정"][:1]]
                body[k] = "\n".join(lines) or "- 기록 없음"
            elif k == "p_plan":
                body[k] = "\n".join(f"- 예정 [{r}]" for r in refs["예정"]) or "- 없음"
            else:
                body[k] = f"- {k} [S1]"
        return schema(sections=[{"key": k, "body": v} for k, v in body.items()]), STATS

    def installed_models(self):
        return ["fake"]

    def unload_all(self):
        return []


@pytest.fixture
def fake():
    f = FakeLLM()
    registry.use_llm(f)
    yield f
    registry._llm = None  # noqa: SLF001


@pytest.fixture
def w(client, db):
    ids = {k: client.post("/api/projects", json={"name": f"{k} 보고", "project_code": f"MR{k}"}).json()["id"] for k in "AB"}
    cs = {n: user_client(db, n) for n in ("dev", "pl", "qa", "out")}
    A, B = ids["A"], ids["B"]
    for pid, n, role in ((A, "dev", "DEVELOPER"), (A, "pl", "PL"), (A, "qa", "TESTER"), (B, "dev", "DEVELOPER")):
        assert client.post(f"/api/projects/{pid}/members", json={"user_id": uid(db, n), "project_role": role}).status_code == 201
    dev = uid(db, "dev")
    w1 = WbsItem(project_id=A, title="결제 API", assignee_user_id=dev, status="IN_PROGRESS", progress=20, planned_end=TODAY + timedelta(days=10))
    w2 = WbsItem(project_id=A, title="환불 API", assignee_user_id=dev, status="NOT_STARTED", planned_end=TODAY + timedelta(days=3))
    wb = WbsItem(project_id=B, title="B 비밀 작업", assignee_user_id=dev, status="IN_PROGRESS", progress=10)
    df = Defect(project_id=A, df_no=1, df_code="DF-001", title="금액 표시 오류", status="OPEN", assignee_user_id=dev, created_by="pl")
    db.add_all([w1, w2, wb, df])
    db.commit()
    c = cs["dev"]
    assert c.patch(f"/api/wbs/{w1.id}", json={"progress": 60}).status_code == 200
    assert c.patch(f"/api/wbs/{wb.id}", json={"progress": 50}).status_code == 200  # in project B
    assert c.post(f"/api/defects/{df.id}/transition", json={"to": "IN_PROGRESS"}).status_code == 200
    assert c.post(f"/api/defects/{df.id}/transition", json={"to": "RESOLVED", "note": "천 단위 구분 기호 추가"}).status_code == 200
    assert c.post(f"/api/work/WBS/{w1.id}/logs", json={"kind": "WORK", "body": "PG 승인 응답 처리 완료"}).status_code == 201
    return {**ids, **cs, "w1": w1.id, "w2": w2.id, "df": df.id}


def _create(c, **kw):
    return c.post("/api/me/reports", json={"kind": "DAILY_PERSONAL", **kw})


def test_personal_report_uses_only_my_records_of_the_project(client, db, w, fake):
    r = _create(w["dev"], project_id=w["A"])
    assert r.status_code == 202, r.text
    rep = r.json()
    assert rep["owner_name"] == "dev" and rep["kind_label"] == "일일 업무보고" and rep["period_start"] == rep["period_end"] == TODAY.isoformat()
    run_jobs()
    d = w["dev"].get(f"/api/reports/{rep['id']}").json()
    v = d["version"]
    kinds = {(s["kind"], s["title"]) for s in v["sources"]}
    assert ("ACHIEVEMENT", "[실적] WBS: 결제 API") in kinds and ("ACHIEVEMENT", "[실적] 결함 DF-001 금액 표시 오류") in kinds
    assert ("ACHIEVEMENT", "[실적] 업무 기록(수행 기록)") in kinds and ("PLAN", "[예정] WBS: 환불 API") in kinds
    assert not any("B 비밀" in t for _, t in kinds)  # another project of mine is not in this report
    done = next(s["body"] for s in v["content"]["sections"] if s["key"] == "p_done")
    assert "(근거 없음)" in next(ln for ln in done.splitlines() if "예정 업무를 실적처럼" in ln)  # a plan is not an achievement
    assert all("(근거 없음)" not in ln for ln in done.splitlines() if ln.startswith("- 실적"))
    assert [t["title"] for t in v["content"]["tables"]] == ["실적 (기록 기준)", "진행 중 · 예정"]
    assert any("기록된 실적: 4건" in f for f in v["content"]["facts"])  # WBS, two defect moves, a work log
    assert d["can_edit"] and d["can_finalize"]
    assert [x["id"] for x in w["dev"].get("/api/me/reports").json()] == [rep["id"]]


def test_only_the_owner_writes_pm_pl_read_after_submission(client, db, w, fake):
    rid = _create(w["dev"], project_id=w["A"]).json()["id"]
    run_jobs()
    assert w["pl"].get(f"/api/reports/{rid}").status_code == 404  # a draft is private
    assert client.get(f"/api/reports/{rid}").status_code == 404  # also for ADMIN
    assert rid not in {x["id"] for x in w["pl"].get("/api/reports").json()}
    assert w["dev"].post(f"/api/reports/{rid}/finalize").status_code == 200  # submit
    pl = w["pl"].get(f"/api/reports/{rid}")
    assert pl.status_code == 200 and pl.json()["can_edit"] is False and rid in {x["id"] for x in w["pl"].get("/api/reports").json()}
    v = pl.json()["version"]
    body = {"sections": v["content"]["sections"], "base_version": pl.json()["current_version"], "title": "고침"}
    assert w["pl"].put(f"/api/reports/{rid}", json=body).status_code == 403
    assert w["pl"].post(f"/api/reports/{rid}/reopen").status_code == 403
    assert w["qa"].get(f"/api/reports/{rid}").status_code == 404  # a tester is not PM / PL
    assert w["out"].get(f"/api/reports/{rid}").status_code == 404
    assert w["dev"].post(f"/api/reports/{rid}/reopen").status_code == 200  # the owner takes it back to edit
    assert w["pl"].get(f"/api/reports/{rid}").status_code == 404


def test_creation_rules(client, w, fake, monkeypatch):
    assert client.post("/api/reports", json={"kind": "DAILY_PERSONAL"}).status_code == 422  # never through the project report route
    assert "DAILY_PERSONAL" not in {k["kind"] for k in client.get("/api/reports/kinds").json()}
    assert _create(w["out"]).status_code == 403  # in no project
    assert _create(w["out"], project_id=w["A"]).status_code == 404
    assert _create(w["dev"], kind="WEEKLY_PERSONAL", period_start="2026-01-01", period_end="2026-03-01").status_code == 422  # > 31 days
    every = _create(w["dev"], kind="WEEKLY_PERSONAL").json()
    assert sorted(every["project_ids"]) == sorted([w["A"], w["B"]]) and every["period_end"] > every["period_start"]
    monkeypatch.setitem(access.PERMISSIONS, "myreport.create", frozenset(ALL - {"DEVELOPER"}))
    assert _create(w["dev"], project_id=w["A"]).status_code == 403


def test_pm_report_quotes_submitted_single_project_reports(client, db, w, fake):
    one = _create(w["dev"], project_id=w["A"]).json()["id"]
    both = _create(w["dev"]).json()["id"]  # A and B together: never quoted (it may mention project B)
    run_jobs()
    for rid in (one, both):
        assert w["dev"].post(f"/api/reports/{rid}/finalize").status_code == 200
    pm = w["pl"].post("/api/reports", json={"kind": "WEEKLY", "project_id": w["A"]})
    assert pm.status_code == 202, pm.text
    run_jobs()
    src = [s for s in w["pl"].get(f"/api/reports/{pm.json()['id']}").json()["version"]["sources"] if s["kind"] == "PERSONAL_REPORT"]
    assert len(src) == 1 and src[0]["title"].startswith("개인 업무보고: dev") and "[S" not in src[0]["text"] and "근거 없음" not in src[0]["text"]
    assert db.scalar(select(Report.owner_user_id).where(Report.id == pm.json()["id"])) is None


def test_a_day_without_records_says_so(client, db, w, fake):
    r = _create(w["qa"], project_id=w["A"]).json()["id"]
    run_jobs()
    v = w["qa"].get(f"/api/reports/{r}").json()["version"]
    assert any("기록된 실적: 0건" in f for f in v["content"]["facts"]) and not any(s["kind"] == "ACHIEVEMENT" for s in v["sources"])
