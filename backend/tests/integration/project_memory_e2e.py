"""PHASE 8-8: Project Memory end-to-end (spec tests 1–12) with real audio, STT, diarization and the local LLM.

Run only through the isolated stack (never against the user's database):

  scripts/offline/run-offline-test.sh project_memory_e2e             # inside the no-network sandbox (test 12)
  SANDBOX=0 scripts/offline/run-offline-test.sh project_memory_e2e   # same isolated stack, network not blocked

Flow: projects A/B → A 1st meeting → (user approves its memory) → B decoy meeting →
A 2nd meeting analysed with A's history → checks → user approves the continuity changes.
The test plays the user for approvals; nothing is approved automatically by the app.
"""

from __future__ import annotations

import os
import sys

if not os.environ.get("OFFLINE_DATA_DIR"):  # lesson from PHASE 8-4: never write test data into the real DB
    sys.exit("run via scripts/offline/run-offline-test.sh project_memory_e2e (isolated database required)")

import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import httpx

from tests.integration.e2e import API, OLLAMA, Check, _llm_calls_since, _llm_log_size, synthesize, wait_job, write_report
from tests.integration.project_scenarios import DECOY, FIRST, SECOND

PIDS = [int(p) for p in os.environ.get("OFFLINE_PIDS", "").split()]
SANDBOXED = os.environ.get("SANDBOX", "1") == "1"
LOCAL = ("127.0.0.1", "[::1]", "localhost", "*:")


class NetWatch(threading.Thread):
    """Every non-loopback endpoint the stack's processes open (lsof every 0.2 s)."""

    def __init__(self, pids):
        super().__init__(daemon=True)
        self.pids, self.seen, self.stop = pids, set(), threading.Event()

    def run(self):
        while not self.stop.is_set():
            for pid in self.pids:
                out = subprocess.run(["lsof", "-nP", "-a", "-p", str(pid), "-i"], capture_output=True, text=True).stdout
                for line in out.splitlines()[1:]:
                    ep = line.split()[8] if len(line.split()) > 8 else ""
                    if ep and not all(part.startswith(LOCAL) for part in ep.split("->")):
                        self.seen.add(ep)
            self.stop.wait(0.2)


def has(text: str, *words: str) -> bool:
    t = (text or "").replace(" ", "").lower()
    return all(w.replace(" ", "").lower() in t for w in words)


def run(c: httpx.Client, sc, project_id: str, audio: Path) -> dict:
    body = {k: getattr(sc, k) for k in ("title", "meeting_date", "attendees", "purpose", "agenda", "instructions")} | {"project_id": project_id}
    m = c.post("/api/meetings", json=body).raise_for_status().json()
    with audio.open("rb") as f:
        c.post(f"/api/meetings/{m['id']}/audio", files={"file": (audio.name, f, "audio/mp4")}, timeout=600).raise_for_status()
    t0, mark = time.time(), _llm_log_size()
    job = c.post(f"/api/meetings/{m['id']}/analyze", json={}).raise_for_status().json()
    job, stages = wait_job(c, job["id"])
    return {
        "id": m["id"], "job": job, "stages": stages, "seconds": round(time.time() - t0, 1), "llm_calls": _llm_calls_since(mark),
        "minutes": c.get(f"/api/meetings/{m['id']}/minutes").json(), "transcript": c.get(f"/api/meetings/{m['id']}/transcript").json(),
    }


def approve(c: httpx.Client, meeting_id: str, kinds: tuple[str, ...]) -> list[dict]:
    """Plays the user: accepts the proposals of the given kinds."""
    props = [p for p in c.get(f"/api/meetings/{meeting_id}/memory-proposals").json()["proposals"] if p["kind"] in kinds]
    if props:
        c.post(f"/api/meetings/{meeting_id}/memory-proposals", json={"items": [{"key": p["key"], "action": "accept"} for p in props]}).raise_for_status()
    return props


def main() -> int:
    checks: list[Check] = []
    add = lambda area, name, ok, detail="": checks.append(Check(area, name, bool(ok), str(detail)[:300]))  # noqa: E731
    watch = NetWatch(PIDS) if PIDS else None
    if watch:
        watch.start()
    work = Path(tempfile.mkdtemp(prefix="lawa-pm8-"))
    print("[pm8] synthesising 3 meetings (test input only)", flush=True)
    audio = {}
    for sc in (FIRST, DECOY, SECOND):
        d = work / sc.name
        d.mkdir()
        audio[sc.name] = synthesize(sc, d)[0]

    with httpx.Client(base_url=API, timeout=120) as c:
        # ---- test 1: create projects ------------------------------------------------------------
        a = c.post("/api/projects", json={"name": "방카슈랑스 테스트 자동화", "project_code": "BANCA", "customer_name": "OO생명", "manager": "김민수 과장",
                                           "status": "IN_PROGRESS", "keywords": ["CheckMATE", "체크메이트"]}).json()
        b = c.post("/api/projects", json={"name": "변액보험 검증", "project_code": "VUL", "status": "IN_PROGRESS"}).json()
        add("1 프로젝트", "프로젝트 생성", a.get("id") and b.get("id"), f"{a.get('project_code')}, {b.get('project_code')}")

        # ---- test 2: meetings per project ------------------------------------------------------
        print("[pm8] A 1차 회의", flush=True)
        pm1 = run(c, FIRST, a["id"], audio["pm1"])
        add("2 회의 등록", "A 1차 회의 처리", pm1["job"]["status"] == "COMPLETED", f"{pm1['job']['status']} {pm1['seconds']}s")
        m1 = pm1["minutes"] or {}
        tasks1 = [x["task"] for x in m1.get("action_items", [])]
        add("LLM 추출", "1차: 업무 4건 추출 (약관·재검증·RPA·보고서)", all(any(has(t, k) for t in tasks1) for k in ("약관", "재검증", "RPA", "보고서")), "; ".join(tasks1))
        add("LLM 추출", "1차: 반올림 결정 추출", any(has(d["content"], "반올림") for d in m1.get("decisions", [])), "; ".join(d["content"] for d in m1.get("decisions", [])))
        add("2 회의 등록", "1차는 첫 회의 → 과거 참조 없음", not (m1.get("historical_context") or {}).get("references"), "")
        approved1 = approve(c, pm1["id"], ("DECISION", "ISSUE", "SUMMARY"))
        add("10 승인", "1차 메모리 승인 (사용자 역할)", approved1, f"{len(approved1)}건 승인")

        print("[pm8] B 회의 (같은 어휘의 다른 프로젝트)", flush=True)
        pb1 = run(c, DECOY, b["id"], audio["pb1"])
        approve(c, pb1["id"], ("DECISION", "ISSUE", "SUMMARY"))
        add("2 회의 등록", "B 회의 처리", pb1["job"]["status"] == "COMPLETED", pb1["job"]["status"])
        projects = {p["project_code"]: p for p in c.get("/api/projects").json()}
        add("2 회의 등록", "프로젝트별 회의 수", (projects["BANCA"]["meeting_count"], projects["VUL"]["meeting_count"]) == (1, 1), "")

        # state of project A before the 2nd meeting (test 10)
        def a_state():
            return (sorted((t["id"], t["status"]) for t in c.get(f"/api/projects/{a['id']}/action-items").json()),
                    sorted((d["id"], d["status"]) for d in c.get(f"/api/projects/{a['id']}/decisions").json()["confirmed"]),
                    sorted((i["id"], i["status"]) for i in c.get(f"/api/projects/{a['id']}/issues").json()["confirmed"]))
        before = a_state()

        # ---- tests 3–9, 11: the 2nd meeting of A, analysed with A's history ---------------------
        print("[pm8] A 2차 회의 (과거 회의 참조)", flush=True)
        pm2 = run(c, SECOND, a["id"], audio["pm2"])
        add("2 회의 등록", "A 2차 회의 처리", pm2["job"]["status"] == "COMPLETED", f"{pm2['job']['status']} {pm2['seconds']}s")
        m2 = pm2["minutes"] or {}
        hc = m2.get("historical_context") or {}
        refs = hc.get("references", [])
        a_meetings = {m["id"] for m in c.get(f"/api/projects/{a['id']}/meetings").json()}
        b_text = "변액보험 오현우 올림으로"
        whole2 = str(m2)
        add("3 범위", "2차가 참조한 기록은 모두 A 프로젝트", refs and all(r["meeting_id"] in a_meetings for r in refs), f"{len(refs)}건")
        add("3 범위", "B 회의 내용이 A 회의록·연속성에 없음", not any(w in whole2 for w in b_text.split()), "")
        hs = c.post(f"/api/projects/{a['id']}/history-search", json={"agenda": ["체크메이트 오류 재검증", "약관 원본 텍스트"], "meeting_date": "2026-12-31"}).json()
        hs_ids = {x["meeting_id"] for k in ("related_meetings", "evidence", "pending_action_items", "previous_decisions", "related_issues") for x in hs[k]}
        add("3 범위", "A 과거 회의 검색에 B 회의 없음", pb1["id"] not in hs_ids and hs_ids <= a_meetings, f"검색 결과 회의 {len(hs_ids)}개")
        add("4 과거 검색", "2차의 관련 과거 회의 = 1차", [m["meeting_id"] for m in hc.get("related_meetings", [])][:1] == [pm1["id"]],
            "; ".join(f"{m['meeting_title']}({m['relevance_reason']})" for m in hc.get("related_meetings", [])))
        add("5 결정 추출", "1차 결정(반올림)이 참조 자료에 포함", any(r["source_type"] in ("DECISION", "PROJECT_DECISION") and has(r["text"], "반올림") for r in refs),
            "; ".join(r["text"] for r in refs if r["source_type"] in ("DECISION", "PROJECT_DECISION")))
        pend = [r["text"] for r in refs if r["source_type"] == "ACTION_ITEM"]
        add("6 미완료 업무", "1차 미완료 업무가 참조 자료에 포함", len(pend) >= 3, "; ".join(pend))

        cont = m2.get("continuity_analysis") or {}
        names = lambda k: [x.get("text") or x.get("task") or "" for x in cont.get(k, [])]  # noqa: E731
        add("7 변경 비교", "완료: 약관 원본 텍스트", any(has(t, "약관") for t in names("completed_items")), f"완료 {names('completed_items')}")
        add("7 변경 비교", "지연: RPA 스케줄", any(has(t, "RPA") for t in names("delayed_items")), f"지연 {names('delayed_items')}")
        add("7 변경 비교", "근거 없는 완료 없음 (재검증·보고서는 완료 아님)", not any(has(t, "재검증") or has(t, "보고서") for t in names("completed_items")), "")
        changed = cont.get("changed_decisions", [])
        add("7 변경 비교", "반올림 결정 변경 (전·후)", any(has(d["before"], "절사") for d in changed),
            "; ".join(f"{d['before']} → {d['after']}" for d in changed) or "없음")
        add("7 변경 비교", "확인되지 않은 업무는 '확인 필요'", any(has(t, "보고서") for t in names("unconfirmed_items")), f"확인 필요 {names('unconfirmed_items')}")
        items2 = m2.get("action_items", [])
        recheck = [x for x in items2 if has(x["task"], "재검증")]
        add("8 중복 방지", "2차 '재검증'은 1차 업무에 연결 (중복 신규 아님)", recheck and all(x.get("related_action_item_id") for x in recheck),
            "; ".join(f"{x['task']} → {x.get('related_action_item_id') or '연결 없음'}" for x in recheck) or "재검증 업무 없음")
        add("8 중복 방지", "신규 업무: 화면 설계 초안", any(has(x.get("task", ""), "화면") for x in cont.get("new_items", [])), f"신규 {names('new_items')}")

        ok_links = all(c.get(f"/api/meetings/{r['meeting_id']}").status_code == 200 and r.get("source_record_id") for r in refs)
        page = c.get(f"/meetings/{pm2['id']}")
        add("9 근거 링크", "참조마다 회의 ID·원본 레코드 ID, 링크 유효", refs and ok_links, f"{len(refs)}건")
        add("9 근거 링크", "연속성 항목에 출처 회의·날짜", all(x.get("meeting_id") and x.get("meeting_date") for k in ("completed_items", "delayed_items", "changed_decisions") for x in cont.get(k, [])), "")
        add("9 근거 링크", "회의록 화면 응답", page.status_code == 200, f"HTTP {page.status_code}")

        # ---- test 10: nothing earlier changed before approval; approval applies it ------------------
        # Records that existed before the 2nd meeting keep their status (the 2nd meeting's own new tasks are expected).
        now = a_state()
        unchanged = all(set(b_part) <= set(n_part) for b_part, n_part in zip(before, now, strict=True))
        add("10 승인 전 보호", "2차 분석 후에도 기존 업무·결정·이슈 상태 그대로", unchanged,
            f"기존 업무 {len(before[0])}·결정 {len(before[1])}·이슈 {len(before[2])} / 2차 분석 후 업무 {len(now[0])}건")
        changes = approve(c, pm2["id"], ("TASK_STATUS", "DECISION_CHANGE", "ISSUE_STATUS"))
        after = a_state()
        st = {t["task"]: t["status"] for t in c.get(f"/api/projects/{a['id']}/action-items").json()}
        add("10 승인 후 반영", "변경 제안 승인 → 상태 반영", changes and after != before,
            f"승인 {len(changes)}건 · " + "; ".join(f"{p['target']['content']}: {p['before']}→{p['after']}" for p in changes))
        add("10 승인 후 반영", "약관 업무 COMPLETED", any(has(k, "약관") and v == "COMPLETED" for k, v in st.items()), "")
        decs = c.get(f"/api/projects/{a['id']}/decisions").json()["confirmed"]
        add("10 승인 후 반영", "결정 변경 이력 (이전 CHANGED → 새 결정)", any(d["status"] == "CHANGED" for d in decs) and any(d["previous_decision_id"] for d in decs),
            "; ".join(f"{d['status']}:{d['decision_content']}" for d in decs))

        # ---- test 11: local model only ------------------------------------------------------------
        models = {x.get("model") for x in pm2["llm_calls"]}
        add("11 로컬 LLM", "2차 분석의 LLM 호출 = 로컬 qwen3:14b", models == {"qwen3:14b"}, f"{len(pm2['llm_calls'])}회 {models}")
        r = c.post(f"/api/meetings/{pm2['id']}/analyze", json={"llm_model": "gpt-oss:120b-cloud", "overwrite_edited": True})
        add("11 로컬 LLM", "클라우드 모델로 분석 요청 거부", r.status_code in (409, 422), f"HTTP {r.status_code}")
        try:
            rr = httpx.post(f"{OLLAMA}/api/chat", json={"model": "gpt-oss:120b-cloud", "stream": False, "messages": [{"role": "user", "content": "hi"}]}, timeout=30)
            add("11 로컬 LLM", "Ollama 클라우드 호출 거부", rr.status_code >= 400, rr.text[:100])
        except httpx.HTTPError as exc:
            add("11 로컬 LLM", "Ollama 클라우드 호출 거부", True, f"연결 거부 {type(exc).__name__}")

    # ---- test 12: no outbound connections --------------------------------------------------------
    if watch:
        watch.stop.set()
        watch.join()
        add("12 폐쇄망", f"외부 연결 ({'샌드박스: 외부·DNS 차단' if SANDBOXED else '차단 없음'})", not watch.seen, ", ".join(sorted(watch.seen)) or "0건")
    shutil.rmtree(work, ignore_errors=True)

    table = ["| 영역 | 항목 | 결과 | 상세 |", "|---|---|---|---|", *[f"| {k.area} | {k.name} | {'✅' if k.ok else '❌'} | {k.detail.replace('|', '/')} |" for k in checks]]
    cont_lines = [f"- {k}: {[x if isinstance(x, str) else (x.get('text') or x.get('task') or x.get('before')) for x in v]}" for k, v in cont.items()
                  if isinstance(v, list) and v and k != "discussion_links"]
    timing = [f"- {n}: {r['seconds']}s, LLM {len(r['llm_calls'])}회 · " + " → ".join(f"{s} {t:.0f}s" for s, t in r["stages"]) for n, r in (("A 1차", pm1), ("B", pb1), ("A 2차", pm2))]
    path = write_report(
        "E2E project memory" + (" offline" if SANDBOXED else ""),
        [
            f"## Project Memory 통합 테스트 ({'sandbox-exec: 외부 네트워크·DNS 차단' if SANDBOXED else '격리 DB, 네트워크 차단 없음'})",
            "실제 음성(TTS 합성) → STT → 화자 분리 → 과거 회의 참조 → 로컬 LLM → 연속성 검증 → 사용자 승인. 승인은 테스트가 사용자 역할로 수행.",
            "\n".join(table),
            "## 처리 시간\n" + "\n".join(timing),
            "## 2차 회의 연속성 분석\n" + "\n".join(cont_lines),
            "## 2차 회의 검토 메모\n" + "\n".join(f"- {n}" for n in m2.get("review_notes", [])),
        ],
    )
    passed = sum(k.ok for k in checks)
    print(f"[pm8] {passed}/{len(checks)} passed · report: {path}")
    for k in checks:
        print(f"  {'✅' if k.ok else '❌'} {k.area} · {k.name}: {k.detail}")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
