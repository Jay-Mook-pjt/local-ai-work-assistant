"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { LEVEL_TONE, RISK_TYPES, TARGET_LABEL, sameThresholds, thresholdsError, valueLine } from "@/lib/risk";
import { getRiskThresholds, listRisks, requestRiskSummary, saveRiskThresholds, setRiskStatus } from "@/services/risks";
import type { RiskList, RiskSignal, RiskStatus, RiskThresholdValues, RiskType } from "@/types/risk";

const STATUS_TABS: { id: RiskStatus; label: string }[] = [
  { id: "OPEN", label: "현재 신호" },
  { id: "DISMISSED", label: "해제한 신호" },
  { id: "GONE", label: "해소된 신호" },
];

function chip(active: boolean) {
  return cx(
    "rounded-full border px-2.5 py-1 text-xs",
    active ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" : "border-slate-300 dark:border-slate-700",
  );
}

function meetingHref(id: string, ts: string | null) {
  return `/meetings/${encodeURIComponent(id)}${ts && /^\d{2}:\d{2}:\d{2}$/.test(ts) ? `?ts=${ts}` : ""}`;
}

const BASIS = "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400";

function SignalRow({ s, onStatus }: { s: RiskSignal; onStatus: (s: RiskSignal, status: "OPEN" | "DISMISSED") => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const act = async (status: "OPEN" | "DISMISSED") => {
    setBusy(true);
    try {
      await onStatus(s, status);
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <Badge className={LEVEL_TONE[s.level]}>{s.level_label}</Badge>
        <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {s.type_label}
          {s.target_type && ` · ${TARGET_LABEL[s.target_type]}`}
        </Badge>
        {s.status === "DISMISSED" && <Badge className={BASIS}>해제함</Badge>}
        {s.status === "GONE" && <Badge className={BASIS}>더 이상 감지되지 않음</Badge>}
      </div>
      <p className="mt-1 text-sm font-medium break-words">{s.subject}</p>
      <p className="mt-0.5 text-sm break-words">{s.summary}</p>
      <p className="muted mt-0.5 text-xs">{valueLine(s)}</p>
      {s.undetermined_reason && (
        <p className="mt-1 text-xs break-words text-amber-700 dark:text-amber-400">판단 보류: {s.undetermined_reason}</p>
      )}
      <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs">
        {s.evidence.length > 0 && (
          <button type="button" className="muted hover:text-indigo-600" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
            {open ? "근거 접기" : `근거 ${s.evidence.length}건 보기`}
          </button>
        )}
        {s.link && (
          <Link href={s.link} className="text-indigo-600 hover:underline dark:text-indigo-400">
            관련 화면 보기
          </Link>
        )}
        {s.status === "OPEN" && (
          <button type="button" disabled={busy} className="muted hover:text-indigo-600 disabled:opacity-50" onClick={() => void act("DISMISSED")}>
            해제
          </button>
        )}
        {s.status === "DISMISSED" && (
          <button type="button" disabled={busy} className="muted hover:text-indigo-600 disabled:opacity-50" onClick={() => void act("OPEN")}>
            다시 표시
          </button>
        )}
      </div>
      {open && (
        <ul className="mt-2 space-y-1.5 border-l-2 border-slate-200 pl-3 dark:border-slate-700">
          {s.evidence.map((e, i) => (
            <li key={i} className="text-xs">
              {e.meeting_id ? (
                <Link href={meetingHref(e.meeting_id, e.timestamp)} className="muted hover:text-indigo-600">
                  {e.date} {e.meeting_title}
                  {e.timestamp && ` · ${e.timestamp}`}
                </Link>
              ) : (
                <span className="muted">
                  {e.date} {e.meeting_title}
                </span>
              )}
              {e.text && <p className="break-words">“{e.text}”</p>}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function SummaryBox({ data, projectId, onQueued }: { data: RiskList; projectId: string; onQueued: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const job = data.summary_job;
  const running = job && (job.status === "PENDING" || job.status === "RUNNING");
  const failed = job && job.status === "FAILED" && (!data.summary || job.created_at > data.summary.created_at);
  const ask = async () => {
    setBusy(true);
    setErr(null);
    try {
      await requestRiskSummary(projectId);
      onQueued();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const levelled = data.signals.some((s) => s.status === "OPEN" && s.level !== "UNDETERMINED");
  return (
    <div className="rounded-lg border border-violet-200 bg-violet-50/50 p-3 dark:border-violet-500/30 dark:bg-violet-500/5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <h3 className="text-sm font-semibold">AI 요약</h3>
          <Badge className="bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300">AI 추정</Badge>
        </div>
        {(levelled || data.summary) && (
          <Button variant="secondary" icon="cpu" loading={busy || !!running} disabled={!levelled || !!running} onClick={ask}>
            {running ? "작성 중" : data.summary ? "다시 만들기" : "AI 요약 만들기"}
          </Button>
        )}
      </div>
      {data.summary ? (
        <>
          <p className="mt-2 text-sm break-words">{data.summary.text}</p>
          <p className="muted mt-1 text-xs">
            로컬 모델 {data.summary.model} · 근거 신호 {data.summary.refs.length}건 · 숫자·근거 번호·표현 검증을 통과한 문장만 저장합니다.
          </p>
          {data.summary.stale && <Alert tone="warning">요약을 만든 뒤 신호가 바뀌었습니다. 위의 기록 기준 결과가 최신입니다.</Alert>}
        </>
      ) : (
        <p className="muted mt-1 text-xs">
          {levelled ? "요청하면 이 Mac의 로컬 모델이 아래 신호를 2~3문장으로 요약합니다. 미래를 예측하는 문장은 저장하지 않습니다." : "요약할 신호가 없습니다. 판단 보류 신호는 요약하지 않습니다."}
        </p>
      )}
      {running && <p className="muted mt-1 text-xs">{job?.message ?? "대기 중"}</p>}
      {failed && <Alert title="AI 요약을 저장하지 못했습니다.">{job?.error}</Alert>}
      {err && <Alert title={err} />}
    </div>
  );
}

/** Project page tab: risk signals found by rules in the project's records. */
export function ProjectRisks({ projectId }: { projectId: string }) {
  const [status, setStatus] = useState<RiskStatus>("OPEN");
  const [type, setType] = useState<RiskType | undefined>();
  const [msg, setMsg] = useState<string | null>(null);
  const { data, error, reload, setData } = useAsync(() => listRisks(projectId, { status, type }), [projectId, status, type], {
    pollMs: 3000,
    shouldPoll: (d) => !!d?.summary_job && (d.summary_job.status === "PENDING" || d.summary_job.status === "RUNNING"),
  });

  const onStatus = async (s: RiskSignal, next: "OPEN" | "DISMISSED") => {
    setMsg(null);
    try {
      await setRiskStatus(s.id, next);
      if (data) setData({ ...data, signals: data.signals.filter((x) => x.id !== s.id) });
      reload();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    }
  };

  const total = data ? Object.values(data.counts).reduce((a, b) => a + (b ?? 0), 0) : 0;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">위험 분석</h2>
          <p className="muted mt-0.5 text-xs">
            회의 기록에서 규칙으로 찾은 위험 신호입니다. 앞으로 일어날 일을 예측하지 않으며, 업무·이슈·결정은 바꾸지 않습니다. 근거가 부족하면 위험도를 정하지 않고 &lsquo;판단 보류&rsquo;로 둡니다.
          </p>
        </div>
        <Link href="/settings#risk" className="text-xs text-indigo-600 hover:underline dark:text-indigo-400">
          기준값 설정
        </Link>
      </div>
      {error && <Alert title="위험 분석을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && (
        <>
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <span className="text-xs font-medium">프로젝트 위험도</span>
            <Badge className={cx("text-sm", LEVEL_TONE[data.overall.level])}>{data.overall.label}</Badge>
            <Badge className={BASIS}>기록 기준</Badge>
            <p className="min-w-0 basis-full text-sm break-words sm:basis-0 sm:flex-1">{data.overall.reason}</p>
            <span className="muted text-xs">
              지난 회의 {data.meetings_held}회 · {data.today} 기준
            </span>
          </div>
          <SummaryBox data={data} projectId={projectId} onQueued={reload} />
          {msg && <Alert title={msg} />}
          <div className="flex flex-wrap gap-1.5">
            {STATUS_TABS.map((t) => (
              <button key={t.id} type="button" className={chip(status === t.id)} onClick={() => setStatus(t.id)}>
                {t.label}
                {t.id === "OPEN" ? ` ${total}` : t.id === "DISMISSED" ? ` ${data.dismissed}` : ""}
              </button>
            ))}
          </div>
          {status === "OPEN" && (
            <div className="flex flex-wrap gap-1.5">
              <button type="button" className={chip(!type)} onClick={() => setType(undefined)}>
                전체
              </button>
              {RISK_TYPES.filter((t) => data.counts[t]).map((t) => (
                <button key={t} type="button" className={chip(type === t)} onClick={() => setType(type === t ? undefined : t)}>
                  {data.signals.find((s) => s.signal_type === t)?.type_label ?? t} {data.counts[t]}
                </button>
              ))}
            </div>
          )}
          {data.signals.length === 0 ? (
            <p className="muted text-sm">
              {status === "OPEN" ? (type ? "이 유형의 신호가 없습니다." : "기준값을 넘는 위험 신호가 없습니다.") : status === "DISMISSED" ? "해제한 신호가 없습니다." : "해소된 신호가 없습니다."}
            </p>
          ) : (
            <ul className="divide-y divide-slate-200 dark:divide-slate-800">
              {data.signals.map((s) => (
                <SignalRow key={s.id} s={s} onStatus={onStatus} />
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

/** Settings screen: the thresholds of the seven signals. */
export function RiskThresholdsCard() {
  const { data, error, loading, setData } = useAsync(getRiskThresholds, []);
  const [draft, setDraft] = useState<RiskThresholdValues | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  if (error) return <Alert title="위험 신호 기준을 불러오지 못했습니다.">{error.message}</Alert>;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const v = draft ?? data.values;
  const invalid = thresholdsError(v, data.labels);
  const dirty = !sameThresholds(v, data.values);

  const setNum = (t: RiskType, k: "low" | "medium" | "high", raw: string) => {
    const n = raw === "" ? NaN : Number(raw);
    setDraft({ ...v, [t]: { ...v[t], [k]: n } });
  };
  const save = async () => {
    setSaving(true);
    setMsg(null);
    try {
      const r = await saveRiskThresholds(v);
      setData(r);
      setDraft(null);
      setMsg({ tone: "success", text: "위험 신호 기준을 저장했습니다. 다음에 위험 분석을 열면 새 기준으로 다시 계산합니다." });
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3 text-sm">
      <p className="muted text-xs">
        값이 &lsquo;낮음&rsquo; 이상이면 신호로 표시하고, &lsquo;보통&rsquo;·&lsquo;높음&rsquo; 이상이면 위험도를 올립니다. &lsquo;같은 업무 반복 지연&rsquo;의 낮음 값은 연속성 분석의 반복 미완료 기준으로도 쓰입니다.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[34rem] text-xs">
          <thead>
            <tr className="muted text-left">
              <th className="py-1.5 pr-2 font-medium">신호</th>
              <th className="px-1 font-medium">사용</th>
              <th className="px-1 font-medium">낮음</th>
              <th className="px-1 font-medium">보통</th>
              <th className="px-1 font-medium">높음</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {RISK_TYPES.map((t) => (
              <tr key={t}>
                <td className="py-1.5 pr-2">
                  <div className="font-medium">{data.labels[t]}</div>
                  <div className="muted">
                    {data.measures[t]} ({data.units[t]})
                  </div>
                </td>
                <td className="px-1">
                  <input
                    type="checkbox"
                    aria-label={`${data.labels[t]} 사용`}
                    checked={v[t].enabled}
                    onChange={(e) => setDraft({ ...v, [t]: { ...v[t], enabled: e.target.checked } })}
                  />
                </td>
                {(["low", "medium", "high"] as const).map((k) => (
                  <td key={k} className="px-1">
                    <input
                      type="number"
                      min={0}
                      max={365}
                      step={1}
                      aria-label={`${data.labels[t]} ${k === "low" ? "낮음" : k === "medium" ? "보통" : "높음"}`}
                      className="field w-16 px-1.5 py-1 text-xs"
                      value={Number.isNaN(v[t][k]) ? "" : v[t][k]}
                      disabled={!v[t].enabled}
                      onChange={(e) => setNum(t, k, e.target.value)}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <label className="flex flex-wrap items-center gap-2 text-xs">
        <span className="font-medium">판단에 필요한 최소 회의 수</span>
        <input
          type="number"
          min={1}
          max={20}
          className="field w-16 px-1.5 py-1 text-xs"
          value={Number.isNaN(v.min_meetings) ? "" : v.min_meetings}
          onChange={(e) => setDraft({ ...v, min_meetings: e.target.value === "" ? NaN : Number(e.target.value) })}
        />
        <span className="muted">이보다 적으면 모든 신호를 &lsquo;판단 보류&rsquo;로 둡니다.</span>
      </label>
      {invalid && <Alert tone="warning">{invalid}</Alert>}
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
      <div className="flex gap-2">
        <Button onClick={save} loading={saving} disabled={!dirty || !!invalid}>
          저장
        </Button>
        <Button variant="secondary" onClick={() => setDraft(data.defaults)} disabled={sameThresholds(v, data.defaults)}>
          기본값으로
        </Button>
        {dirty && (
          <Button variant="secondary" onClick={() => setDraft(null)}>
            되돌리기
          </Button>
        )}
      </div>
    </div>
  );
}
