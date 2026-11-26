"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Icon } from "@/components/common/Icon";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Field, Loading, PageHeader, cx } from "@/components/common/ui";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { presetPeriod } from "@/lib/report";
import { EXECUTION_LABEL, KIND_LABEL, STEP_LABEL, SUBSTEP_LABEL, isActive, stepActions } from "@/lib/workflow";
import { listMeetings } from "@/services/meetings";
import { cancelExecution, decideStep, getExecution, listExecutions, listWorkflows, pendingSteps, refreshExecution, retryExecution, runWorkflow } from "@/services/workflows";
import type { ExecutionStatus, StepStatus, WorkflowExecutionDetail, WorkflowStep } from "@/types/workflow";

const ID = /^[0-9a-f]{32}$/;
const EXEC_TONE: Record<ExecutionStatus, string> = {
  RUNNING: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  WAITING: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  COMPLETED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  FAILED: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  REJECTED: "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300",
  CANCELLED: "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};
const DOT: Record<StepStatus, string> = {
  PENDING: "border-slate-300 bg-white dark:border-slate-600 dark:bg-slate-900",
  RUNNING: "border-indigo-500 bg-indigo-500",
  WAITING: "border-amber-500 bg-amber-400",
  DONE: "border-emerald-500 bg-emerald-500",
  FAILED: "border-red-500 bg-red-500",
  SKIPPED: "border-slate-400 bg-slate-300 dark:bg-slate-600",
  REJECTED: "border-slate-500 bg-slate-500",
};

function ExecBadge({ s }: { s: ExecutionStatus }) {
  return <Badge className={EXEC_TONE[s]}>{EXECUTION_LABEL[s]}</Badge>;
}

/** Approve / reject / skip with an optional note; approving the report step finalises the report. */
function StepDecision({ executionId, step, onDone }: { executionId: string; step: WorkflowStep; onDone: (d: WorkflowExecutionDetail) => void }) {
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState<null | "approve" | "reject" | "skip">(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const actions = stepActions(step.kind, step.status, step.skippable);
  if (!actions.length && !step.link) return null;
  const go = async () => {
    if (!confirm) return;
    setBusy(true);
    setError(null);
    try {
      onDone(await decideStep(executionId, step.name, confirm, note));
      setConfirm(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setConfirm(null);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-2 space-y-2 rounded-lg border border-amber-200 bg-amber-50/60 p-3 dark:border-amber-500/30 dark:bg-amber-500/5">
      {step.guide && <p className="text-xs">{step.guide}</p>}
      <div className="flex flex-wrap items-center gap-2">
        {step.link && (
          <Link href={step.link} className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-white dark:border-slate-700 dark:hover:bg-slate-800">
            열어서 확인하기 <Icon name="file" className="h-3.5 w-3.5" />
          </Link>
        )}
        {actions.length > 0 && (
          <input className="field w-auto flex-1 py-1.5 text-xs" placeholder="메모 (선택)" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} aria-label="결정 메모" />
        )}
        {actions.includes("approve") && <Button onClick={() => setConfirm("approve")}>승인</Button>}
        {actions.includes("reject") && (
          <Button variant="secondary" onClick={() => setConfirm("reject")}>
            반려
          </Button>
        )}
        {actions.includes("skip") && (
          <Button variant="secondary" onClick={() => setConfirm("skip")}>
            건너뛰기
          </Button>
        )}
      </div>
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      <ConfirmDialog
        open={confirm !== null}
        title={confirm === "approve" ? `‘${step.label}’ 단계를 승인할까요?` : confirm === "reject" ? "반려하고 워크플로를 끝낼까요?" : "이 단계를 건너뛸까요?"}
        tone={confirm === "reject" ? "danger" : "primary"}
        confirmLabel={confirm === "approve" ? "승인" : confirm === "reject" ? "반려" : "건너뛰기"}
        loading={busy}
        onCancel={() => setConfirm(null)}
        onConfirm={() => void go()}
      >
        {confirm === "approve" && (step.name === "review_report" ? "승인하면 보고서가 확정됩니다(보고서 화면에서 확정 해제 가능). 승인 기록은 감사 로그에 남습니다." : "승인하면 다음 단계로 넘어갑니다. 승인 기록은 감사 로그에 남습니다.")}
        {confirm === "reject" && "워크플로가 반려로 끝납니다. 지금까지 만든 회의록·보고서 초안은 그대로 남습니다."}
        {confirm === "skip" && "이 단계를 하지 않고 다음으로 넘어갑니다. 메일은 보내지 않습니다."}
      </ConfirmDialog>
    </div>
  );
}

function Detail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const { data, error, setData } = useAsync(() => getExecution(id), [id], { pollMs: 3000, shouldPoll: (d) => !!d && isActive(d.status) });
  const [busy, setBusy] = useState<null | "retry" | "refresh" | "cancel">(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  if (error) return <Alert title="실행 정보를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  const act = async (kind: "retry" | "refresh" | "cancel", fn: () => Promise<WorkflowExecutionDetail>) => {
    setBusy(kind);
    setActionError(null);
    try {
      setData(await fn());
      onChanged();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
      setConfirmCancel(false);
    }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold">{data.label}</h2>
          <p className="muted mt-0.5 text-xs break-words">
            {data.target_title} · 시작 {formatDateTime(data.created_at)} ({data.created_by})
            {data.finished_at && ` · 종료 ${formatDateTime(data.finished_at)}`}
          </p>
        </div>
        <ExecBadge s={data.status} />
      </div>
      {data.error && <Alert title={data.status === "REJECTED" ? "반려되었습니다." : "멈춘 단계가 있습니다."}>{data.error}</Alert>}
      {actionError && <Alert title="처리하지 못했습니다.">{actionError}</Alert>}
      <ol className="relative space-y-3 border-l border-slate-200 pl-5 dark:border-slate-800">
        {data.steps.map((s) => (
          <li key={s.name} className="relative">
            <span className={cx("absolute top-1.5 -left-[1.6rem] h-3 w-3 rounded-full border-2", DOT[s.status])} aria-hidden />
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className={cx("font-medium", s.status === "PENDING" && "muted")}>{s.label}</span>
              <span className="muted text-xs">{KIND_LABEL[s.kind]}</span>
              <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{STEP_LABEL[s.status]}</Badge>
              {s.attempt > 1 && <span className="muted text-xs">시도 {s.attempt}회</span>}
            </div>
            {/* approval / person steps explain themselves in the decision box; afterwards the decision is shown instead */}
            {s.message && (s.kind === "AUTO" || s.kind === "WAIT" || (s.kind === "USER" && s.status === "DONE")) && <p className="muted mt-0.5 text-xs">{s.message}</p>}
            {s.error && <p className="mt-0.5 text-xs text-red-600 dark:text-red-400">{s.error}</p>}
            {s.decided_by && (
              <p className="muted mt-0.5 text-xs">
                {s.status === "REJECTED" ? "반려" : s.status === "SKIPPED" ? "건너뜀" : "승인"}: {s.decided_by}
                {s.finished_at && ` · ${formatDateTime(s.finished_at)}`}
                {s.decision_note && ` · “${s.decision_note}”`}
              </p>
            )}
            {s.substeps.length > 0 && (
              <ul className="muted mt-1 space-y-0.5 text-xs">
                {s.substeps.map((x, i) => (
                  <li key={i}>
                    · {SUBSTEP_LABEL[x.name] ?? x.name}: {x.status === "DONE" ? "완료" : x.status === "FAILED" ? "실패" : x.status === "RUNNING" ? "진행 중" : x.status}
                    {x.error && ` — ${x.error}`}
                  </li>
                ))}
              </ul>
            )}
            {s.status === "WAITING" && (s.kind === "APPROVAL" || s.kind === "USER") && (
              <StepDecision executionId={data.id} step={s} onDone={(d) => (setData(d), onChanged())} />
            )}
            {s.status !== "WAITING" && s.link && s.status !== "PENDING" && (
              <Link href={s.link} className="mt-0.5 inline-block text-xs text-indigo-600 hover:underline dark:text-indigo-400">
                열기
              </Link>
            )}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
        {data.status === "FAILED" && (
          <Button icon="refresh" loading={busy === "retry"} onClick={() => void act("retry", () => retryExecution(id))}>
            실패한 단계부터 다시 실행
          </Button>
        )}
        {isActive(data.status) && (
          <Button variant="secondary" icon="refresh" loading={busy === "refresh"} onClick={() => void act("refresh", () => refreshExecution(id))}>
            지금 상태 확인
          </Button>
        )}
        {(isActive(data.status) || data.status === "FAILED") && (
          <Button variant="ghost" onClick={() => setConfirmCancel(true)}>
            워크플로 취소
          </Button>
        )}
      </div>
      <ConfirmDialog
        open={confirmCancel}
        title="워크플로를 취소할까요?"
        tone="danger"
        confirmLabel="취소하기"
        loading={busy === "cancel"}
        onCancel={() => setConfirmCancel(false)}
        onConfirm={() => void act("cancel", () => cancelExecution(id))}
      >
        남은 단계를 실행하지 않습니다. 이미 만든 회의록·보고서와 보낸 메일은 그대로 남습니다.
      </ConfirmDialog>
    </div>
  );
}

function StartForm({ onStarted, initialMeeting }: { onStarted: (id: string) => void; initialMeeting: string | null }) {
  const { data: defs } = useAsync(() => listWorkflows(), []);
  const [name, setName] = useState(initialMeeting ? "meeting_to_report" : "weekly_report");
  const [meeting, setMeeting] = useState(initialMeeting ?? "");
  const [project, setProject] = useState("");
  const [[from, to], setPeriod] = useState<[string, string]>(() => presetPeriod("this_week"));
  const { data: meetings } = useAsync(() => listMeetings({}), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const def = defs?.find((d) => d.name === name);
  const ready = def?.target === "meeting" ? !!meeting : !!project && !!from && !!to && from <= to;
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const ex = await runWorkflow(name, def?.target === "meeting" ? { meeting_id: meeting } : { project_id: project, period_start: from, period_end: to });
      onStarted(ex.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-3">
      <Field label="워크플로" htmlFor="wf-name" hint={def?.description}>
        <select id="wf-name" className="field" value={name} onChange={(e) => setName(e.target.value)}>
          {defs?.map((d) => (
            <option key={d.name} value={d.name}>
              {d.label}
            </option>
          ))}
        </select>
      </Field>
      {def && (
        <p className="muted text-xs">
          단계: {def.steps.map((s) => `${s.label}${s.kind === "APPROVAL" ? "(승인)" : s.kind === "USER" ? "(직접)" : ""}`).join(" → ")}
        </p>
      )}
      {def?.target === "meeting" ? (
        <Field label="회의" required htmlFor="wf-meeting" hint="음성만 올린 회의면 분석부터 시작하고, 이미 분석된 회의면 검토 단계부터 진행합니다.">
          <select id="wf-meeting" className="field" value={meeting} onChange={(e) => setMeeting(e.target.value)}>
            <option value="">회의 선택</option>
            {meetings?.map((m) => (
              <option key={m.id} value={m.id}>
                {formatDate(m.meeting_date)} · {m.title}
              </option>
            ))}
          </select>
        </Field>
      ) : (
        <>
          <Field label="프로젝트" required htmlFor="wf-project">
            <ProjectSelect id="wf-project" value={project} onChange={setProject} emptyLabel="프로젝트 선택" />
          </Field>
          <Field label="기간" htmlFor="wf-from" error={from && to && from > to ? "시작일이 종료일보다 늦습니다." : undefined}>
            <div className="flex flex-wrap items-center gap-2">
              <input id="wf-from" type="date" className="field w-auto" value={from} onChange={(e) => setPeriod([e.target.value, to])} aria-label="시작일" />
              <span className="muted">~</span>
              <input type="date" className="field w-auto" value={to} onChange={(e) => setPeriod([from, e.target.value])} aria-label="종료일" />
              <button type="button" className="rounded border border-slate-300 px-2 py-1 text-xs dark:border-slate-700" onClick={() => setPeriod(presetPeriod("this_week"))}>
                이번 주
              </button>
              <button type="button" className="rounded border border-slate-300 px-2 py-1 text-xs dark:border-slate-700" onClick={() => setPeriod(presetPeriod("last_week"))}>
                지난주
              </button>
            </div>
          </Field>
        </>
      )}
      <Button icon="plus" disabled={!ready} loading={busy} onClick={() => void start()}>
        시작
      </Button>
      {error && <Alert title="시작하지 못했습니다.">{error}</Alert>}
    </div>
  );
}

function WorkflowView() {
  const params = useSearchParams();
  const meetingParam = params.get("meeting");
  const [selected, setSelected] = useState<string | null>(null);
  const [filter, setFilter] = useState<"ACTIVE" | "">("ACTIVE");
  const execs = useAsync(() => listExecutions(filter || undefined), [filter], { pollMs: 4000, shouldPoll: (d) => !!d?.some((x) => isActive(x.status)) });
  const pending = useAsync(() => pendingSteps(), [], { pollMs: 4000, shouldPoll: () => true });
  const reload = () => {
    execs.reload();
    pending.reload();
  };
  const active = selected ?? execs.data?.[0]?.id ?? null;
  return (
    <>
      <PageHeader
        title="워크플로"
        description="회의 분석 → 검토 → 보고서 → 메일처럼 여러 단계를 이어서 진행합니다. 확정·발송처럼 결과가 남는 단계는 사람이 승인하거나 직접 해야 넘어갑니다. 실패한 단계만 다시 실행할 수 있습니다."
      />
      <div className="grid gap-5 xl:grid-cols-[22rem_1fr]">
        <div className="space-y-5">
          <Card title={`승인·확인 대기${pending.data ? ` (${pending.data.length})` : ""}`}>
            {pending.data && !pending.data.length && <p className="muted text-sm">기다리는 단계가 없습니다.</p>}
            <ul className="space-y-2">
              {pending.data?.map((p) => (
                <li key={`${p.execution_id}-${p.step.name}`}>
                  <button
                    type="button"
                    onClick={() => setSelected(p.execution_id)}
                    className="w-full rounded-lg border border-amber-200 px-3 py-2 text-left text-sm hover:bg-amber-50 dark:border-amber-500/30 dark:hover:bg-amber-500/10"
                  >
                    <span className="font-medium">{p.step.label}</span> <span className="muted text-xs">({KIND_LABEL[p.step.kind]})</span>
                    <span className="muted block text-xs break-words">
                      {p.workflow_label} · {p.target_title}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="새 워크플로">
            <StartForm initialMeeting={meetingParam && ID.test(meetingParam) ? meetingParam : null} onStarted={(id) => (setSelected(id), setFilter("ACTIVE"), reload())} />
          </Card>
          <Card
            title="실행 목록"
            action={
              <select className="field w-auto py-1 text-xs" value={filter} onChange={(e) => setFilter(e.target.value as "ACTIVE" | "")} aria-label="실행 목록 필터">
                <option value="ACTIVE">진행 중</option>
                <option value="">전체</option>
              </select>
            }
          >
            {execs.error && <Alert title="불러오지 못했습니다.">{execs.error.message}</Alert>}
            {!execs.data && !execs.error && <Loading />}
            {execs.data && !execs.data.length && <EmptyState icon="tasks" title="실행한 워크플로가 없습니다." />}
            <ul className="space-y-1">
              {execs.data?.map((x) => (
                <li key={x.id}>
                  <button
                    type="button"
                    onClick={() => setSelected(x.id)}
                    className={cx(
                      "w-full rounded-lg px-2.5 py-2 text-left text-sm",
                      active === x.id ? "bg-indigo-50 dark:bg-indigo-500/15" : "hover:bg-slate-100 dark:hover:bg-slate-800",
                    )}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate font-medium">{x.label}</span>
                      <ExecBadge s={x.status} />
                    </span>
                    <span className="muted block truncate text-xs">
                      {x.target_title}
                      {x.current_label && isActive(x.status) && ` · ${x.current_label}`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        </div>
        <Card>{active ? <Detail key={active} id={active} onChanged={reload} /> : <EmptyState icon="tasks" title="왼쪽에서 워크플로를 시작하거나 고르세요." />}</Card>
      </div>
    </>
  );
}

export default function WorkflowPage() {
  return (
    <Suspense fallback={<Loading />}>
      <WorkflowView />
    </Suspense>
  );
}
