"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useDeferredValue, useState } from "react";
import { Alert, Badge, Card, EmptyState, Field, Loading, PageHeader, Tabs } from "@/components/common/ui";
import { DecisionThreads } from "@/components/decision/DecisionThreads";
import { SourceChip } from "@/components/meeting/SourceChip";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { RecordFilterBar } from "@/components/project/RecordFilters";
import { useAsync } from "@/hooks/useAsync";
import { BY_LABEL, CERTAINTY_LABEL, CERTAINTY_TONE, STATE_LABEL, STATE_TONE } from "@/lib/decisionThread";
import { listDecisions, type RecordFilters } from "@/services/tasks";

const STATUS: Record<string, [string, string]> = {
  ACTIVE: ["유효", "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300"],
  CHANGED: ["변경됨", "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300"],
  CANCELLED: ["취소", "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300"],
  ON_HOLD: ["보류", "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"],
  RECORDED: ["회의록 기록", "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"],
};

type View = "list" | "threads";
const ID = /^[0-9a-f]{32}$/;

function DecisionList() {
  const [f, setF] = useState<RecordFilters>({ kind: "ALL" });
  const q = useDeferredValue(f.q ?? "");
  const { data, error, loading } = useAsync(() => listDecisions({ ...f, q }), [JSON.stringify({ ...f, q })]);
  return (
    <Card>
      <RecordFilterBar
        f={f}
        set={(p) => setF((o) => ({ ...o, ...p }))}
        kinds={[["ALL", "전체"], ["CONFIRMED", "확정 결정"], ["RECORDED", "회의록 기록"]]}
        statuses={[["ACTIVE", "유효"], ["CHANGED", "변경됨"], ["CANCELLED", "취소"], ["ON_HOLD", "보류"]]}
      />
      {error && <Alert title="결정사항을 불러오지 못했습니다.">{error.message}</Alert>}
      {loading && !data && <Loading />}
      {data &&
        (data.length ? (
          <ul className="space-y-2">
            {data.map((d) => {
              const [label, tone] = STATUS[d.status] ?? [d.status, ""];
              const replaced = d.kind === "CONFIRMED" && d.status !== "ACTIVE";
              return (
                <li key={d.id} className="rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-800">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <Badge className={tone}>{label}</Badge>
                    {d.certainty && (
                      <Badge className={CERTAINTY_TONE[d.certainty]}>
                        {CERTAINTY_LABEL[d.certainty]}
                        {d.certainty_by ? ` · ${BY_LABEL[d.certainty_by] ?? d.certainty_by}` : ""}
                      </Badge>
                    )}
                    {d.thread_state && d.thread_state !== "CONFIRMED" && <Badge className={STATE_TONE[d.thread_state]}>흐름: {STATE_LABEL[d.thread_state]}</Badge>}
                    {d.project && <span className="muted font-mono text-xs">{d.project.project_code}</span>}
                    {d.meeting_id && d.meeting_title && d.meeting_date && <SourceChip s={{ meeting_id: d.meeting_id, meeting_title: d.meeting_title, meeting_date: d.meeting_date }} />}
                    {d.timestamp && d.timestamp !== "미확인" && <span className="muted font-mono text-xs">[{d.timestamp}]</span>}
                  </div>
                  <p className={replaced ? "line-through opacity-70" : ""}>{d.content}</p>
                  {d.previous && <p className="muted mt-1 text-xs">변경 전: <span className="line-through">{d.previous}</span></p>}
                  {d.replaced_by && <p className="mt-1 text-xs">→ 변경 후: <b>{d.replaced_by}</b></p>}
                  {d.evidence && <p className="muted mt-1 text-xs">근거: &ldquo;{d.evidence}&rdquo;</p>}
                </li>
              );
            })}
          </ul>
        ) : (
          <EmptyState icon="check" title="조건에 맞는 결정사항이 없습니다." />
        ))}
    </Card>
  );
}

function DecisionsView() {
  const search = useSearchParams();
  const router = useRouter();
  const view: View = search.get("view") === "threads" ? "threads" : "list";
  const pq = search.get("project");
  const project = pq && ID.test(pq) ? pq : "";
  const go = (v: View, p = project) => router.replace(`/decisions?view=${v}${p ? `&project=${p}` : ""}`, { scroll: false });
  return (
    <>
      <PageHeader title="결정사항" description="사용자가 확정한 프로젝트 결정과 회의록에 기록된 결정을 함께 봅니다. '결정 흐름'에서는 같은 주제의 결정이 어떻게 바뀌었고 무엇이 충돌하는지 봅니다." />
      <Tabs tabs={[{ id: "list", label: "목록" }, { id: "threads", label: "결정 흐름" }]} value={view} onChange={(v) => go(v)} />
      <div className="mt-4">
        {view === "list" ? (
          <DecisionList />
        ) : (
          <Card>
            <div className="mb-4 max-w-sm">
              <Field label="프로젝트" htmlFor="dt-project">
                <ProjectSelect id="dt-project" value={project} onChange={(id) => go("threads", id)} />
              </Field>
            </div>
            {project ? <DecisionThreads projectId={project} /> : <p className="muted text-sm">결정 흐름은 프로젝트별로 만듭니다. 프로젝트를 선택하세요.</p>}
          </Card>
        )}
      </div>
    </>
  );
}

export default function DecisionsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <DecisionsView />
    </Suspense>
  );
}
