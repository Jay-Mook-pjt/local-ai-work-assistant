"""PI-9: Project Intelligence end to end — directive scenarios 1–10 + performance, with real audio (TTS), STT,
diarization, the local LLM (qwen3:14b) and the local embedding model (bge-m3).

Run only through the isolated stack (never against the user's database):

  scripts/offline/run-offline-test.sh project_intel_e2e             # inside the no-network sandbox
  SANDBOX=0 scripts/offline/run-offline-test.sh project_intel_e2e   # same isolated stack, network not blocked

Scenarios (as mapped in docs/PI-analysis.md):
  1 new project → briefing says there are no past records       6 repeated issue / repeated unfinished work
  2 briefing before a meeting, with sources and checked AI text  7 another project's records never appear
  3 follow-up of earlier work across meetings                     8 document search (words + meaning), project scope
  4 schedule change (absolute → changed → relative)               9 nothing changes without the user's approval
  5 conflicting decisions / a proposal is not a decision         10 closed network, local models only
The test plays the user for approvals; nothing is approved automatically by the app.
"""

from __future__ import annotations

import os
import sys

if not os.environ.get("OFFLINE_DATA_DIR"):
    sys.exit("run via scripts/offline/run-offline-test.sh project_intel_e2e (isolated database required)")

import io
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

import httpx

from tests.integration.e2e import Check, Sampler, _llm_calls_since, _llm_log_size, client, synthesize, wait_job, write_report
from tests.integration.intel_scenarios import CONFLICT, DECOY, DOCS, REPEAT, SCHED
from tests.integration.project_memory_e2e import PIDS, SANDBOXED, NetWatch, approve, has
from tests.integration.scenarios import long_scenario

DB_PATH = Path(os.environ["OFFLINE_DATA_DIR"]) / "meeting.db"
DECOY_WORDS = ("변액", "오현우", "1월 5일")


def db_rows(sql: str, *args) -> list[tuple]:
    with sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True) as con:  # read-only look at the isolated test DB
        return con.execute(sql, args).fetchall()


def wait_idle(timeout: float = 900) -> float:
    """Waits until no background job (briefing, embeddings, decision check, risk summary) is waiting or running."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if db_rows("select count(*) from background_jobs where status in ('PENDING','RUNNING')")[0][0] == 0:
            return time.time() - t0
        time.sleep(1)
    raise TimeoutError("background jobs")


def run(c: httpx.Client, sc, project_id: str, audio: Path, sample: bool = False) -> dict:
    body = {k: getattr(sc, k) for k in ("title", "meeting_date", "attendees", "purpose", "agenda", "instructions")} | {"project_id": project_id}
    m = c.post("/api/meetings", json=body).raise_for_status().json()
    with audio.open("rb") as f:
        c.post(f"/api/meetings/{m['id']}/audio", files={"file": (audio.name, f, "audio/mp4")}, timeout=600).raise_for_status()
    sampler = Sampler() if sample else None
    if sampler:
        sampler.start()
    t0, mark = time.time(), _llm_log_size()
    job = c.post(f"/api/meetings/{m['id']}/analyze", json={}).raise_for_status().json()
    job, stages = wait_job(c, job["id"])
    secs = round(time.time() - t0, 1)
    if sampler:
        sampler.stop.set()
        sampler.join()
    full = c.get(f"/api/jobs/{job['id']}").json()
    metrics = {r["stage"]: r["seconds"] for r in (full.get("metrics") or [])}
    return {"id": m["id"], "job": job, "stages": stages, "seconds": secs, "metrics": metrics, "llm_calls": _llm_calls_since(mark),
            "minutes": c.get(f"/api/meetings/{m['id']}/minutes").json(),
            "memory": (sampler.peak_worker, sampler.peak_ollama, sampler.min_free_pct) if sampler else None}


def briefing(c: httpx.Client, pid: str, scheduled: str, agenda: list[str]) -> tuple[dict, float]:
    t0 = time.time()
    b = c.post(f"/api/projects/{pid}/briefings", json={"scheduled_date": scheduled, "agenda": agenda, "attendees": ["김민수 과장", "박정우 책임"]}).raise_for_status().json()
    while b["status"] == "PENDING" and time.time() - t0 < 600:
        time.sleep(2)
        b = c.get(f"/api/briefings/{b['id']}").json()
    return b, round(time.time() - t0, 1)


def timed(c: httpx.Client, url: str) -> tuple[dict, float]:
    t0 = time.perf_counter()
    r = c.get(url).raise_for_status().json()
    return r, round((time.perf_counter() - t0) * 1000, 1)


def main() -> int:  # noqa: PLR0915 - one scripted user session
    checks: list[Check] = []
    add = lambda area, name, ok, detail="": checks.append(Check(area, name, bool(ok), str(detail)[:400]))  # noqa: E731
    perf: list[str] = []
    watch = NetWatch(PIDS) if PIDS else None
    if watch:
        watch.start()
    work = Path(tempfile.mkdtemp(prefix="lawa-pi9-"))
    long_sc = long_scenario()
    print("[pi9] synthesising 10 meetings (test input only)", flush=True)
    audio = {}
    t_syn = time.time()
    for sc in (*SCHED, *CONFLICT, *REPEAT, DECOY, long_sc):
        d = work / sc.name
        d.mkdir()
        audio[sc.name] = synthesize(sc, d)[0]
    perf.append(f"- 음성 합성(테스트 입력 준비): {time.time() - t_syn:.0f}s")
    runs: dict[str, dict] = {}

    with client(180) as c:
        mk = lambda name, code: c.post("/api/projects", json={"name": name, "project_code": code, "status": "IN_PROGRESS"}).raise_for_status().json()  # noqa: E731
        P = {"PORTAL": mk("고객 포털 개편", "PORTAL"), "MOBILE": mk("모바일 앱 출시", "MOBILE"), "MIGR": mk("데이터 이관", "MIGR"),
             "DECOY": mk("변액보험 검증", "VUL"), "LONG": mk("정기 운영", "OPS")}
        pid = {k: v["id"] for k, v in P.items()}

        # ---- scenario 1: a new project has no past records ------------------------------------------------
        b0, _ = briefing(c, pid["PORTAL"], "2026-11-02", ["약관 원본 수급", "오픈 일정"])
        secs0 = (b0.get("content") or {}).get("sections", {})
        add("1 신규 프로젝트", "첫 회의 브리핑: 과거 기록 없음 안내, 기록 섹션·AI 질문 없음",
            b0["status"] == "READY" and any("과거 기록이 없" in n for n in (b0.get("notes") or [])) and not any(s["items"] for s in secs0.values())
            and not ((b0.get("content") or {}).get("ai") or {}).get("questions"), "; ".join(b0.get("notes") or []))

        def meet(sc, key, sample=False):
            print(f"[pi9] {sc.title}", flush=True)
            r = run(c, sc, pid[key], audio[sc.name], sample)
            runs[sc.name] = r
            add("회의 처리", f"{sc.title} 분석 완료", r["job"]["status"] == "COMPLETED", f"{r['job']['status']} {r['seconds']}s")
            approve(c, r["id"], ("DECISION", "ISSUE", "SUMMARY"))  # the user confirms the minutes' decisions / issues
            return r

        meet(SCHED[0], "PORTAL")
        meet(DECOY, "DECOY")

        # ---- scenario 9: nothing earlier changes before approval -------------------------------------------
        def tasks(p):
            return sorted((t["id"], t["status"], t["assignee"], t.get("due_date")) for t in c.get("/api/tasks", params={"project": p, "status": "ALL"}).json())
        before = tasks(pid["PORTAL"])
        s2 = meet(SCHED[1], "PORTAL")
        after = tasks(pid["PORTAL"])
        add("9 승인 전 보호", "2차 분석 후 기존 업무의 상태·담당자·마감일 그대로", set(before) <= set(after), f"기존 {len(before)}건 / 분석 후 {len(after)}건")
        props = c.get(f"/api/meetings/{s2['id']}/memory-proposals").json()["proposals"]
        due = [p for p in props if p["kind"] == "TASK_DUE"]
        add("4 일정 변경", "기한 변경 → 마감일 변경 제안(규칙 제안, 승인 대기)", due and due[0]["content"] == "2026-11-25",
            "; ".join(f"{p['before']} → {p['after']} ({p['content']})" for p in due) or f"제안 종류 {[p['kind'] for p in props]}")
        if due:
            approve(c, s2["id"], ("TASK_DUE",))
            first = due[0]["target"]["record_id"]
            hist = c.get(f"/api/tasks/{first}/history").json()
            row = next((t for t in c.get("/api/tasks", params={"project": pid["PORTAL"], "status": "ALL"}).json() if t["id"] == first), {})
            add("9 승인 후 반영", "승인 → 1차 업무 마감일 2026-11-25, 이력에 승인·근거", row.get("due_date") == "2026-11-25"
                and any(h["field"] == "due_date" and h["source"] == "APPROVAL" and h.get("evidence") for h in hist), f"{row.get('due_date')} · 이력 {len(hist)}건")

        # ---- scenario 2: briefing before the 3rd meeting -------------------------------------------------
        b2, b2_s = briefing(c, pid["PORTAL"], "2026-11-16", ["약관 원본 텍스트 수급 점검"])
        perf.append(f"- 회의 브리핑(실제 LLM 질문·안건 포함): {b2_s}s")
        sec = (b2.get("content") or {}).get("sections", {})
        src = b2.get("sources") or []
        refs = {s["ref"] for s in src}
        ai = (b2.get("content") or {}).get("ai") or {}
        portal_meetings = {m["id"] for m in c.get(f"/api/projects/{pid['PORTAL']}/meetings").json()}
        add("2 회의 브리핑", "기록 섹션: 미완료 업무에 약관 수급, 지난 결정에 오픈일", any(has(str(i), "약관") for i in sec.get("open_tasks", {}).get("items", []))
            and any(has(str(i), "오픈") for i in sec.get("last_decisions", {}).get("items", [])), ", ".join(f"{k} {len(v['items'])}" for k, v in sec.items()))
        add("2 회의 브리핑", "일정 변경 이력 섹션에 2차 회의의 기한 변경(11월 25일)", any(has(str(i), "기한 변경") and has(str(i), "11월 25일") for i in sec.get("schedule_changes", {}).get("items", [])),
            str(sec.get("schedule_changes", {}).get("items", []))[:200])
        qs = ai.get("questions", []) + ai.get("agenda", [])
        add("2 회의 브리핑", "AI 질문·안건: 1건 이상, 모든 근거 번호가 실제 기록", qs and all(set(q["refs"]) <= refs and q["refs"] for q in qs),
            " / ".join(q["text"] for q in qs)[:300])
        add("7 프로젝트 분리", "브리핑 근거는 모두 이 프로젝트 기록, 다른 프로젝트 내용 없음",
            src and not any(w in str(b2.get("content")) + str(src) for w in DECOY_WORDS)
            and all(any(mid in str(s.get("link")) for mid in portal_meetings) for s in src if "meeting" in str(s.get("link"))), f"근거 {len(src)}건")

        meet(SCHED[2], "PORTAL")

        # ---- scenario 3 / 4: follow-up and schedule changes ----------------------------------------------
        fin = c.get(f"/api/projects/{pid['PORTAL']}/findings", params={"origin": "RULE"}).json()
        kinds = {(f["finding_type"], f["aspect"], f["meeting_id"]) for f in fin["items"]}
        add("4 일정 변경", "2차: 기한 날짜 변경(CHANGED·SCHEDULE)", ("CHANGED", "SCHEDULE", runs["s2"]["id"]) in kinds, sorted(kinds))
        add("4 일정 변경", "3차: 상대 기한 '다음 주 금요일'은 날짜로 바꾸지 않고 확인 필요", ("NEEDS_CONFIRMATION", "SCHEDULE", runs["s3"]["id"]) in kinds, "")
        s3_tasks = c.get("/api/tasks", params={"project": pid["PORTAL"], "status": "ALL", "meeting_id": runs["s3"]["id"]}).json()
        terms = [t for t in s3_tasks if has(t["task"], "약관")]
        tl = c.get(f"/api/tasks/{terms[0]['id']}/timeline").json() if terms else {}
        add("3 후속 업무", "3차 약관 업무가 1·2차 업무와 한 흐름으로 연결(3개 회의)", tl and len({x["meeting_id"] for x in tl["chain"]}) == 3,
            f"연결 회의 {len({x['meeting_id'] for x in tl.get('chain', [])})}개" if tl else "약관 업무 없음")
        add("3 후속 업무", "같은 업무 3회 미완료 언급 표시", ("DELAYED", "MENTION", runs["s3"]["id"]) in kinds and terms and terms[0].get("repeated_meetings") == 3,
            f"반복 표시 {terms[0].get('repeated_meetings') if terms else None}")

        # ---- scenario 5: conflicting decisions --------------------------------------------------------------
        for sc in CONFLICT:
            meet(sc, "MOBILE")
        th = c.get(f"/api/projects/{pid['MOBILE']}/decision-threads").json()
        launch = [t for t in th["threads"] if any(has(i["content"], "출시일") for i in t["items"])]
        add("5 상충 결정", "출시일 12월 10일 → 12월 17일(변경 표현 없음) = 충돌", launch and launch[0]["state"] == "CONFLICT"
            and any(e["kind"] == "CONFLICT" for e in launch[0]["events"]), "; ".join(f"{t['state']}: " + " → ".join(i["content"] for i in t["items"]) for t in launch))
        push = [t for t in th["threads"] if any(has(i["content"], "푸시") for i in t["items"])]
        add("5 상충 결정", "푸시 알림(검토만 함)은 확정 결정으로 보지 않음", not push or push[0]["state"] != "CONFIRMED",
            "; ".join(f"{t['state']} ({', '.join(i['certainty'] for i in t['items'])})" for t in push) or "결정으로 추출되지 않음")
        wait_idle()

        # ---- scenario 6: repeated issue / unfinished work ---------------------------------------------------
        for sc in REPEAT:
            meet(sc, "MIGR")
        wait_idle()
        risks, _ = timed(c, f"/api/projects/{pid['MIGR']}/risks")
        sig = {s["signal_type"]: s for s in risks["signals"]}
        add("6 반복 이슈", "테스트 서버 사양 부족: 3회 회의 반복 → 위험 신호", "REPEATED_ISSUE" in sig and sig["REPEATED_ISSUE"]["value"] == 3,
            f"{sig['REPEATED_ISSUE']['summary']} ({sig['REPEATED_ISSUE']['level_label']})" if "REPEATED_ISSUE" in sig else f"신호 {list(sig)}")
        add("6 반복 이슈", "이관 스크립트 검증: 3회 미완료 → 반복 지연 신호", "REPEATED_DELAY" in sig and sig["REPEATED_DELAY"]["value"] >= 3,
            sig["REPEATED_DELAY"]["summary"] if "REPEATED_DELAY" in sig else f"신호 {list(sig)}")
        intel_m, _ = timed(c, f"/api/projects/{pid['MIGR']}/intelligence")
        add("6 반복 이슈", "인텔리전스 탭 반복 이슈 = 3회", intel_m["repeated_issues"]["items"] and intel_m["repeated_issues"]["items"][0]["count"] == 3,
            str([(x["subject"], x["count"]) for x in intel_m["repeated_issues"]["items"]]))

        # local LLM risk summary: kept only if it passes the checks
        r = c.post(f"/api/projects/{pid['MIGR']}/risks/summary")
        t0 = time.time()
        wait_idle()
        summ = c.get(f"/api/projects/{pid['MIGR']}/risks").json()
        job = summ.get("summary_job") or {}
        perf.append(f"- 위험 AI 요약: {time.time() - t0:.1f}s ({job.get('status')})")
        add("AI 요약", "위험 요약: 검증 통과 문장만 저장(실패 시 저장 안 함)", r.status_code == 202 and (
            (job.get("status") == "COMPLETED" and summ["summary"]) or (job.get("status") == "FAILED" and not summ["summary"])),
            (summ["summary"] or {}).get("text") or job.get("error"))

        # ---- scenario 8: documents (words + meaning), project scope -----------------------------------------
        for key in ("MOBILE", "DECOY"):
            name, body = DOCS[key]
            c.post(f"/api/projects/{pid[key]}/documents", files={"file": (name, io.BytesIO(body.encode()), "text/markdown")}).raise_for_status()
        t0 = time.time()
        wait_idle()
        perf.append(f"- 문서 색인 + 의미 검색 준비(2개 문서 + 회의 기록): {time.time() - t0:.1f}s")
        st = c.get("/api/knowledge/semantic", params={"project_id": pid["MOBILE"]}).json()
        add("8 문서 검색", "의미 검색 준비 완료(로컬 bge-m3)", st["covered"] == st["total"] and st["total"] > 0, f"{st['covered']}/{st['total']}")
        t0 = time.perf_counter()
        word = c.post("/api/search", json={"project_id": pid["MOBILE"], "query": "결제 모듈 외부 업체", "kinds": ["DOCUMENT"]}).json()
        q_ms = round((time.perf_counter() - t0) * 1000)
        meaning = c.post("/api/search", json={"project_id": pid["MOBILE"], "query": "카드 승인 실패 시 알림", "kinds": ["DOCUMENT"]}).json()
        syn = c.post("/api/search", json={"project_id": pid["MOBILE"], "query": "외주 페이먼트 연결 방식", "kinds": ["DOCUMENT"]}).json()
        names = lambda res: [d["document_title"] for d in res["documents"]]  # noqa: E731
        add("8 문서 검색", "단어 검색: 이 프로젝트 문서만(다른 프로젝트의 결제 정책 없음)", word["documents"] and all("변액" not in n for n in names(word)), names(word))
        add("8 문서 검색", "장애 대응 질의 → 해당 문단", any(has(d["text"], "연속 3회") for d in meaning["documents"]), [d["match"] for d in meaning["documents"]])
        add("8 문서 검색", "동의어 질의(단어 겹침 적음)도 결과는 이 프로젝트 문서만", all("변액" not in n for n in names(syn)),
            f"{names(syn)} {[(d['match'], d.get('similarity')) for d in syn['documents']]} · 의미 검색 {syn['semantic']}")
        perf.append(f"- 문서 검색 응답(질문 임베딩 포함): {q_ms}ms")

        # ---- scenario 7: project scope everywhere -------------------------------------------------------------
        decoy_ids = {runs["d1"]["id"]}
        leaks = []
        for key in ("PORTAL", "MOBILE", "MIGR"):
            for url in (f"/api/projects/{pid[key]}/findings", f"/api/projects/{pid[key]}/decision-threads", f"/api/projects/{pid[key]}/risks?status=ALL",
                        f"/api/projects/{pid[key]}/intelligence"):
                text = c.get(url).text
                if any(i in text for i in decoy_ids) or any(w in text for w in DECOY_WORDS):
                    leaks.append(url)
        add("7 프로젝트 분리", "연속성·결정 흐름·위험·인텔리전스에 다른 프로젝트 회의·내용 없음", not leaks, ", ".join(leaks) or "0건")
        hs = c.post(f"/api/projects/{pid['PORTAL']}/history-search", json={"agenda": ["약관 원본 텍스트 수급", "테스트 서버 사양"], "meeting_date": "2026-12-31"}).json()
        hs_ids = {x["meeting_id"] for k in ("related_meetings", "evidence", "pending_action_items", "previous_decisions", "related_issues") for x in hs[k]}
        add("7 프로젝트 분리", "과거 회의 검색에 다른 프로젝트 회의 없음", hs_ids and not hs_ids & decoy_ids, f"회의 {len(hs_ids)}개")

        # ---- dashboard numbers vs the other screens --------------------------------------------------------------
        for key in ("PORTAL", "MOBILE", "MIGR"):
            intel, cold = timed(c, f"/api/projects/{pid[key]}/intelligence")
            _, warm = timed(c, f"/api/projects/{pid[key]}/intelligence")
            all_t = c.get("/api/tasks", params={"project": pid[key], "status": "ALL"}).json()
            open_t = c.get("/api/tasks", params={"project": pid[key]}).json()
            add("인텔리전스", f"{key}: 업무 수 = 업무 화면(전체·미완료)", (intel["tasks"]["total"], intel["tasks"]["open"]) == (len(all_t), len(open_t)),
                f"{intel['tasks']['total']}/{intel['tasks']['open']} vs {len(all_t)}/{len(open_t)}")
            perf.append(f"- 인텔리전스 탭 {key}: 첫 요청 {cold}ms · 다시 요청 {warm}ms")
        sc_items = c.get(f"/api/projects/{pid['PORTAL']}/intelligence").json()["schedule_changes"]["items"]
        add("인텔리전스", "PORTAL 일정 변경 내역: 회의 발언 2건 + 승인 반영 1건", sorted(x["source"] for x in sc_items) == ["APPROVAL", "RULE", "RULE"],
            [(x["before"], x["after"], x["source_label"]) for x in sc_items])

        # ---- performance: a long meeting in its own project ------------------------------------------------------
        print("[pi9] 긴 회의(성능)", flush=True)
        lr = run(c, long_sc, pid["LONG"], audio["long"], sample=True)
        runs["long"] = lr
        add("성능", "긴 회의 분석 완료", lr["job"]["status"] == "COMPLETED", f"{lr['seconds']}s")
        wait_idle()
        for key in ("LONG",):
            _, cold = timed(c, f"/api/projects/{pid[key]}/intelligence")
            _, warm = timed(c, f"/api/projects/{pid[key]}/intelligence")
            perf.append(f"- 인텔리전스 탭 LONG: 첫 요청 {cold}ms · 다시 요청 {warm}ms")

        # ---- scenario 10: local models only ---------------------------------------------------------------------
        models = {x.get("model") for r in runs.values() for x in r["llm_calls"]}
        add("10 폐쇄망", "모든 회의 분석의 LLM = 로컬 qwen3:14b", models == {"qwen3:14b"}, f"{sum(len(r['llm_calls']) for r in runs.values())}회 {models}")
        emb = db_rows("select model, count(*) from embedding_cache group by model")
        add("10 폐쇄망", "임베딩 = 로컬 bge-m3만", emb and {m for m, _ in emb} == {"bge-m3"}, emb)

    if watch:
        watch.stop.set()
        watch.join()
        add("10 폐쇄망", f"외부 연결 ({'샌드박스: 외부·DNS 차단' if SANDBOXED else '차단 없음'})", not watch.seen, ", ".join(sorted(watch.seen)) or "0건")
    shutil.rmtree(work, ignore_errors=True)

    # ---- measurements from the isolated DB ------------------------------------------------------------------------
    cache = db_rows("select kind, count(*), sum(hits) from intel_cache group by kind order by kind")
    jobs = db_rows("select kind, count(*), round(avg((julianday(finished_at)-julianday(started_at))*86400),2), "
                   "round(max((julianday(finished_at)-julianday(started_at))*86400),2), sum(status='FAILED') from background_jobs group by kind order by kind")
    emb_n = db_rows("select count(*) from embedding_cache")[0][0]
    perf.append("- 데이터 지문 캐시(intel_cache): " + ", ".join(f"{k} {n}개·재사용 {h or 0}회" for k, n, h in cache))
    perf.append("- 백그라운드 작업(종류: 건수·평균·최대·실패): " + "; ".join(f"{k}: {n}건 {a}s/{m}s 실패 {f}" for k, n, a, m, f in jobs))
    perf.append(f"- 임베딩 캐시 {emb_n}개 문장(같은 문장은 한 번만 계산)")
    rows = []
    for name, r in runs.items():
        m = r["metrics"]
        rows.append(f"| {name} | {r['seconds']} | {m.get('stt', '-')} | {m.get('llm', '-')} | {m.get('intelligence', '-')} | {len(r['llm_calls'])} |")
    mem = runs["long"]["memory"]
    perf.append(f"- 긴 회의 메모리 최대: Worker {mem[0]:.1f}GB · Ollama 적재 모델 {mem[1]:.1f}GB · 시스템 여유 최저 {mem[2]:.0f}%" if mem else "")
    stage_names = sorted({k for r in runs.values() for k in r["metrics"]})

    table = ["| 영역 | 항목 | 결과 | 상세 |", "|---|---|---|---|", *[f"| {k.area} | {k.name} | {'✅' if k.ok else '❌'} | {k.detail.replace('|', '/')} |" for k in checks]]
    path = write_report(
        "E2E project intelligence" + (" offline" if SANDBOXED else ""),
        [
            f"## Project Intelligence 통합 테스트 ({'sandbox-exec: 외부 네트워크·DNS 차단' if SANDBOXED else '격리 DB, 네트워크 차단 없음'})",
            "실제 음성(TTS 합성) → STT → 화자 분리 → 로컬 LLM(qwen3:14b) → 규칙 점검·결정 흐름·위험 신호 → 브리핑·검색(bge-m3)·인텔리전스. 승인은 테스트가 사용자 역할로 수행.",
            "\n".join(table),
            "## 회의별 처리 시간(초)\n| 회의 | 전체 | 전사 | LLM | 인텔리전스 후처리 | LLM 호출 |\n|---|---|---|---|---|---|\n" + "\n".join(rows)
            + f"\n\n단계 기록 이름: {', '.join(stage_names)}",
            "## 성능·캐시\n" + "\n".join(p for p in perf if p),
        ],
    )
    passed = sum(k.ok for k in checks)
    print(f"[pi9] {passed}/{len(checks)} passed · report: {path}")
    for k in checks:
        print(f"  {'✅' if k.ok else '❌'} {k.area} · {k.name}: {k.detail}")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
