"use client";

// Role-based workspace PHASE 7 — executing a test run case by case: steps and expected result, earlier attempts, one-click
// result (P · F · B), and a defect registered right from a failure (linked to that result). Recording and registering use the
// existing SI-I routes; GET /api/test-runs/{id}/execute only reads.

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Badge, Button, Callout, FormField, Input, NativeSelect, PageHeader, Panel, ProgressBar, StatusBadge, Textarea, notify } from "@/components/ui";
import { DashboardError, DashboardLoading } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { formatDateTime } from "@/lib/format";
import { OUTCOME_LABEL, SHORTCUT, nextUndone, outcomeError, type Outcome } from "@/lib/qualityFlow";
import { createDefect, recordResult } from "@/services/quality";
import { getExecView } from "@/services/qualityFlow";
import type { Severity } from "@/types/quality";
import type { ExecItem, ExecView } from "@/types/qualityFlow";

const RESULT_TONE = { PASS: "success", FAIL: "danger", BLOCKED: "warning", NOT_RUN: "neutral" } as const;
const SEVERITY: { id: Severity; label: string }[] = [
  { id: "CRITICAL", label: "치명" },
  { id: "MAJOR", label: "중대" },
  { id: "MINOR", label: "경미" },
  { id: "TRIVIAL", label: "사소" },
];

function DefectForm({ v, item, resultId, note, onDone }: { v: ExecView; item: ExecItem; resultId: string; note: string; onDone: () => void }) {
  const [title, setTitle] = useState(`${item.case.title} — ${note.split("\n")[0].slice(0, 80)}`);
  const [severity, setSeverity] = useState<Severity>("MAJOR");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    if (!title.trim()) return setError("결함 제목을 적으세요.");
    setBusy(true);
    setError(null);
    try {
      const steps = [item.case.precondition ? `사전 조건: ${item.case.precondition}` : "", ...item.case.steps.map((s, i) => `${i + 1}. ${s}`), `기대 결과: ${item.case.expected}`]
        .filter(Boolean)
        .join("\n");
      const d = await createDefect(v.project_id, { title: title.trim(), severity, description: note, steps_to_reproduce: steps, found_in_result_id: resultId });
      notify.success(`${d.df_code} 결함을 등록했습니다.`);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2 rounded-md border border-danger/30 bg-danger-subtle p-3">
      <p className="text-small font-semibold text-danger-text">이 결과로 결함 등록</p>
      <div className="grid gap-2 sm:grid-cols-[1fr_8rem]">
        <FormField id="df-title" label="결함 제목">
          <Input id="df-title" maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
        </FormField>
        <FormField id="df-sev" label="심각도">
          <NativeSelect id="df-sev" value={severity} onChange={(e) => setSeverity(e.target.value as Severity)} className="w-full">
            {SEVERITY.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      <p className="text-caption text-muted-foreground">설명에는 적은 내용이, 재현 절차에는 케이스의 사전 조건 · 절차 · 기대 결과가 들어갑니다. 이 수행 결과와 연결됩니다.</p>
      {error && <Callout tone="danger">{error}</Callout>}
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="sm" onClick={onDone}>
          등록하지 않음
        </Button>
        <Button variant="primary" size="sm" loading={busy} onClick={() => void save()}>
          결함 등록
        </Button>
      </div>
    </div>
  );
}

function CaseCard({ v, item, onRecorded, onNext }: { v: ExecView; item: ExecItem; onRecorded: () => void; onNext: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<Outcome | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ resultId: string; note: string } | null>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const canRun = v.can.record && !item.case.deleted && item.case.status === "ACTIVE";

  const record = async (result: Outcome) => {
    const err = outcomeError(result, note);
    setError(err);
    if (err) {
      noteRef.current?.focus();
      return;
    }
    setBusy(result);
    try {
      const r = await recordResult(v.id, { test_case_id: item.case.id, result, note: note.trim() || null });
      notify.success(`${item.case.tc_code} ${OUTCOME_LABEL[result]}`);
      onRecorded();
      if (result === "PASS") {
        setNote("");
        onNext();
      } else {
        setFailed({ resultId: r.recorded.id, note: note.trim() });
        setNote("");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  // P / F / B outside text fields
  const recordRef = useRef(record);
  useEffect(() => {
    recordRef.current = record;
  });
  useEffect(() => {
    if (!canRun) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName) || t.isContentEditable) return;
      const outcome = SHORTCUT[e.key.toLowerCase()];
      if (outcome) {
        e.preventDefault();
        void recordRef.current(outcome);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canRun]);

  return (
    <Panel
      title={
        <span>
          <span className="font-mono">{item.case.tc_code}</span> {item.case.title}
        </span>
      }
      meta={<StatusBadge status={item.latest.result} label={item.done ? item.latest.result_label : "미실행"} tone={RESULT_TONE[item.done ? item.latest.result : "NOT_RUN"]} />}
      bodyClassName="space-y-4 p-4"
    >
      <div className="flex flex-wrap gap-1.5">
        {item.case.requirements.map((r) => (
          <Badge key={r} tone="outline">
            {r}
          </Badge>
        ))}
        {item.case.status !== "ACTIVE" && <Badge tone="warning">사용 안 함</Badge>}
      </div>
      {item.case.precondition && (
        <section>
          <h3 className="mb-1 text-small font-semibold text-foreground-secondary">사전 조건</h3>
          <p className="text-body break-words whitespace-pre-wrap">{item.case.precondition}</p>
        </section>
      )}
      <section>
        <h3 className="mb-1 text-small font-semibold text-foreground-secondary">절차</h3>
        {item.case.steps.length ? (
          <ol className="list-decimal space-y-1 pl-5 text-body">
            {item.case.steps.map((s, i) => (
              <li key={i} className="break-words">
                {s}
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-small text-muted-foreground">절차가 없습니다.</p>
        )}
      </section>
      <section>
        <h3 className="mb-1 text-small font-semibold text-foreground-secondary">기대 결과</h3>
        <p className="text-body break-words whitespace-pre-wrap">{item.case.expected || "–"}</p>
      </section>

      {failed ? (
        <DefectForm v={v} item={item} resultId={failed.resultId} note={failed.note} onDone={() => (setFailed(null), onNext())} />
      ) : canRun ? (
        <section className="space-y-2 border-t border-border pt-4">
          <FormField id="exec-note" label="수행 내용" hint="실패 · 차단은 무엇이 어떻게 달랐는지 꼭 적으세요. 단축키: P 통과 · F 실패 · B 차단 (입력 칸 밖에서)">
            <Textarea id="exec-note" ref={noteRef} rows={3} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />
          </FormField>
          {error && <Callout tone="danger">{error}</Callout>}
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="secondary" onClick={onNext}>
              건너뛰기
            </Button>
            <Button variant="secondary" loading={busy === "BLOCKED"} disabled={!!busy} onClick={() => void record("BLOCKED")}>
              차단 (B)
            </Button>
            <Button variant="danger" loading={busy === "FAIL"} disabled={!!busy} onClick={() => void record("FAIL")}>
              실패 (F)
            </Button>
            <Button variant="primary" loading={busy === "PASS"} disabled={!!busy} onClick={() => void record("PASS")}>
              통과 (P)
            </Button>
          </div>
        </section>
      ) : null}

      {item.attempts.some((a) => a.executed_at) && (
        <section className="border-t border-border pt-4">
          <h3 className="mb-2 text-small font-semibold text-foreground-secondary">이전 수행</h3>
          <ol className="space-y-2">
            {[...item.attempts].reverse().filter((a) => a.executed_at).map((a) => (
              <li key={a.id} className="rounded-sm border border-border px-3 py-2 text-small">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{a.attempt}회차</span>
                  <StatusBadge status={a.result} label={a.result_label} tone={RESULT_TONE[a.result]} />
                  <span className="text-muted-foreground">
                    {a.executed_by} · {a.executed_at ? formatDateTime(a.executed_at) : ""}
                  </span>
                </div>
                {a.note && <p className="mt-1 break-words whitespace-pre-wrap">{a.note}</p>}
                {a.defects.map((d) => (
                  <Link key={d.id} href={`/me/tasks/DEFECT/${d.id}`} className="mt-1 mr-2 inline-flex text-primary hover:underline">
                    {d.df_code} {d.title} · {d.status_label}
                  </Link>
                ))}
              </li>
            ))}
          </ol>
        </section>
      )}
    </Panel>
  );
}

function Execute() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const valid = /^[0-9a-f]{32}$/.test(id);
  const data = useAsync(() => (valid ? getExecView(id) : Promise.reject(new Error("테스트 차수를 찾을 수 없습니다."))), [id]);
  const [current, setCurrent] = useState<string | null>(() => {
    const c = params.get("case");
    return c && /^[0-9a-f]{32}$/.test(c) ? c : null;
  });
  const v = data.data;
  if (data.error && !v) return <DashboardError message={data.error.message} onRetry={data.reload} />;
  if (!v) return <DashboardLoading />;
  const active = v.items.find((i) => i.case.id === current) ?? v.items.find((i) => i.case.id === v.next_case_id) ?? v.items[0];
  const goNext = () => setCurrent(nextUndone(v.items, active?.case.id ?? null) ?? active?.case.id ?? null);

  return (
    <>
      <PageHeader
        back={{ href: "/quality", label: "테스트 · 품질" }}
        title={v.name}
        meta={<StatusBadge status={v.status} label={v.status_label} />}
        description={`${v.project ? `${v.project.code} · ${v.project.name} · ` : ""}${v.test_level_label} · ${v.progress.done}/${v.progress.total} 수행${v.owner ? ` · 담당 ${v.owner}` : ""}`}
        actions={
          <Link href={`/projects/${v.project_id}?tab=quality`} className="text-small font-medium text-primary hover:underline">
            프로젝트 품질 탭
          </Link>
        }
      />
      <ProgressBar value={Math.round((v.progress.rate ?? 0) * 100)} label={`${v.progress.done}/${v.progress.total}`} className="mb-5 max-w-md" />
      {v.closed_note && <Callout tone="info" className="mb-4">{v.closed_note}</Callout>}
      {!v.items.length ? (
        <Callout tone="info">이 차수에 케이스가 없습니다. 프로젝트 품질 탭에서 케이스를 넣으세요.</Callout>
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-[18rem_minmax(0,1fr)]">
          <Panel title="케이스" meta={<span className="text-small text-muted-foreground">{v.items.length}</span>} bodyClassName="max-h-[70vh] overflow-y-auto p-0">
            <ul className="divide-y divide-border">
              {v.items.map((i) => (
                <li key={i.case.id}>
                  <button
                    type="button"
                    aria-current={i.case.id === active?.case.id}
                    onClick={() => setCurrent(i.case.id)}
                    className="flex w-full min-w-0 items-center gap-2 px-3 py-2 text-left hover:bg-surface-muted aria-[current=true]:bg-primary-subtle"
                  >
                    <span className="shrink-0 font-mono text-caption">{i.case.tc_code}</span>
                    <span className="min-w-0 flex-1 truncate text-small">{i.case.title}</span>
                    <StatusBadge status={i.latest.result} label={i.done ? i.latest.result_label : "미실행"} tone={RESULT_TONE[i.done ? i.latest.result : "NOT_RUN"]} />
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
          {active && (
            <CaseCard
              key={active.case.id}
              v={v}
              item={active}
              onRecorded={() => {
                setCurrent(active.case.id); // stay on this case (a failure opens the defect form here)
                data.reload();
              }}
              onNext={goNext}
            />
          )}
        </div>
      )}
    </>
  );
}

export default function ExecutePage() {
  return (
    <Suspense fallback={<DashboardLoading />}>
      <Execute />
    </Suspense>
  );
}
