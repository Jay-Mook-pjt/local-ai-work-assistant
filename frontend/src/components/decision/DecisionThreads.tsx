"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { BY_LABEL, CERTAINTY_LABEL, CERTAINTY_TONE, STATE_LABEL, STATE_ORDER, STATE_TONE, valueTrail } from "@/lib/decisionThread";
import { listThreads, rebuildThreads, setCertainty } from "@/services/decisionThreads";
import type { Certainty, DecisionThread, ThreadState } from "@/types/decisionThread";

const CERTAINTIES: Certainty[] = ["CONFIRMED", "PROPOSED", "DEFERRED", "UNKNOWN"];

function ThreadCard({ t, onChanged }: { t: DecisionThread; onChanged: (t: DecisionThread) => void }) {
  const [open, setOpen] = useState(t.state !== "CONFIRMED" || t.change_count > 0);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const trail = valueTrail(t.items.filter((i) => i.certainty === "CONFIRMED"));
  const eventAt = new Map(t.events.map((e) => [e.to_ref, e]));
  const change = async (id: string, c: Certainty) => {
    setBusy(id);
    setErr(null);
    try {
      onChanged(await setCertainty(id, c));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  return (
    <li className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <Badge className={STATE_TONE[t.state]}>{t.state_label}</Badge>
        {t.change_count > 0 && <Badge className="bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300">변경 {t.change_count}회</Badge>}
        <span className="muted text-xs">
          결정 {t.item_count}건 · {t.first_date}
          {t.latest_date && t.latest_date !== t.first_date ? ` ~ ${t.latest_date}` : ""}
        </span>
        <button type="button" className="muted ml-auto text-xs hover:text-indigo-600" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "접기" : "변경 이력 보기"}
        </button>
      </div>
      <p className="mt-1.5 text-sm">
        <span className="muted text-xs">현재 유효 결정 </span>
        {t.current ? <b>{t.current}</b> : <span className="muted">없음 (확정된 결정 없음)</span>}
      </p>
      {trail && <p className="mt-0.5 text-xs text-violet-700 dark:text-violet-300">확정 값 변화: {trail}</p>}
      {t.needs.map((n) => (
        <p key={n} className="mt-1 text-xs text-amber-700 dark:text-amber-400">
          확인 필요: {n}
        </p>
      ))}
      {open && (
        <ol className="mt-3 space-y-2 border-l border-slate-200 pl-3 dark:border-slate-700">
          {t.items.map((i) => {
            const e = eventAt.get(i.source_ref);
            return (
              <li key={i.id} className={cx("text-sm", i.is_current && "font-medium")}>
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  {i.meeting_id ? (
                    <Link href={`/meetings/${i.meeting_id}${i.timestamp ? `?ts=${i.timestamp}` : ""}`} className="muted hover:text-indigo-600">
                      {i.meeting_date} {i.meeting_title}
                      {i.timestamp ? ` · ${i.timestamp}` : ""}
                    </Link>
                  ) : (
                    <span className="muted">{i.meeting_date}</span>
                  )}
                  <Badge className={CERTAINTY_TONE[i.certainty]}>{CERTAINTY_LABEL[i.certainty]}</Badge>
                  <span className="muted">
                    {BY_LABEL[i.certainty_by] ?? i.certainty_by}
                    {i.certainty_why ? ` · “${i.certainty_why}”` : ""}
                  </span>
                  {e && (
                    <Badge className={e.kind === "CHANGE" ? "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300" : "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300"}>
                      {e.kind === "CHANGE" ? "변경" : "충돌"} · {e.what.join("·")}
                    </Badge>
                  )}
                  {i.is_current && <Badge className="bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300">현재 유효</Badge>}
                </div>
                <p className="mt-0.5 break-words">{i.content}</p>
                {i.evidence && i.evidence !== i.content && <p className="muted text-xs break-words">원문 발언: “{i.evidence}”</p>}
                <label className="muted mt-1 inline-flex items-center gap-1 text-xs">
                  확정 여부 직접 지정
                  <select
                    className="field w-auto py-0.5 text-xs"
                    value={i.certainty}
                    disabled={busy === i.id}
                    onChange={(ev) => void change(i.id, ev.target.value as Certainty)}
                    aria-label={`${i.content} 확정 여부`}
                  >
                    {CERTAINTIES.map((c) => (
                      <option key={c} value={c}>
                        {CERTAINTY_LABEL[c]}
                      </option>
                    ))}
                  </select>
                </label>
              </li>
            );
          })}
        </ol>
      )}
      {err && <p className="mt-1 text-xs text-red-600">{err}</p>}
    </li>
  );
}

/** PI-5: one project's decisions grouped by subject — what stands now, how it changed, what conflicts. */
export function DecisionThreads({ projectId }: { projectId: string }) {
  const [state, setState] = useState<ThreadState | undefined>();
  const [qDraft, setQ] = useState("");
  const q = useDeferredValue(qDraft);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { data, error, reload, setData } = useAsync(() => listThreads(projectId, { state, q }), [projectId, state, q]);
  const total = data ? Object.values(data.counts).reduce((a, b) => a + (b ?? 0), 0) : 0;
  const rebuild = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await rebuildThreads(projectId);
      setMsg("결정 흐름을 다시 만들었습니다. 표현으로 판단할 수 없는 문장은 로컬 AI가 작업자에서 이어서 추정합니다(AI 추정은 확정으로 세지 않습니다).");
      reload();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-3">
      <p className="muted text-xs">
        같은 주제의 결정을 회의 순서로 묶었습니다. 확정 여부는 원문 발언의 표현(확정했습니다·하기로 했습니다 / 검토·제안 / 보류)으로 판단하며, 마지막 발언이라는 이유만으로 확정으로 보지 않습니다. 결정 기록 자체는
        바꾸지 않습니다.
      </p>
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          onClick={() => setState(undefined)}
          className={cx("rounded-full border px-2.5 py-1 text-xs", !state ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" : "border-slate-300 dark:border-slate-700")}
        >
          전체 {total}
        </button>
        {STATE_ORDER.map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => setState(state === s ? undefined : s)}
            className={cx(
              "rounded-full border px-2.5 py-1 text-xs",
              state === s ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" : "border-slate-300 dark:border-slate-700",
            )}
          >
            {STATE_LABEL[s]} {data?.counts[s] ?? 0}
          </button>
        ))}
        <input className="field ml-auto w-48 py-1 text-xs" placeholder="결정 내용 검색" maxLength={100} value={qDraft} onChange={(e) => setQ(e.target.value)} aria-label="결정 흐름 검색" />
        <Button variant="secondary" icon="refresh" className="px-2.5 py-1 text-xs" loading={busy} onClick={rebuild}>
          다시 만들기
        </Button>
      </div>
      {data && data.pending_ai > 0 && <p className="muted text-xs">표현으로 판단하지 못한 문장 {data.pending_ai}건은 로컬 AI 추정 대기 중입니다.</p>}
      {msg && <Alert tone="info">{msg}</Alert>}
      {error && <Alert title="결정 흐름을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && data.threads.length === 0 && <EmptyState icon="check" title={total ? "조건에 맞는 결정 흐름이 없습니다." : "이 프로젝트에 기록된 결정이 없습니다."} />}
      {data && data.threads.length > 0 && (
        <ul className="space-y-2">
          {data.threads.map((t) => (
            <ThreadCard key={t.id} t={t} onChanged={(nt) => setData({ ...data, threads: data.threads.map((x) => (x.id === t.id ? nt : x)) })} />
          ))}
        </ul>
      )}
    </div>
  );
}

export function DecisionThreadsCard({ projectId }: { projectId: string }) {
  return (
    <Card title="결정 흐름">
      <DecisionThreads projectId={projectId} />
    </Card>
  );
}
