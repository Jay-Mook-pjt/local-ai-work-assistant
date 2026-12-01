"use client";

// Test & quality (role-based workspace PHASE 7): overview of the visible projects and the runs to execute, the retest
// queue, defects and requirement coverage. Cases, runs and results are kept in the project's 품질 tab and the run execution
// screen (/quality/runs/[id]).

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { DefectDialog, DefectTable } from "@/components/si/Quality";
import { Callout, EmptyState, FormField, NativeSelect, PageHeader, Panel, ProgressBar, Spinner, Tabs, cn } from "@/components/ui";
import { CoverageList, RetestQueue } from "@/components/workspace/QualityViews";
import { useAsync } from "@/hooks/useAsync";
import { DEFECT_LABEL, DEFECT_STATUSES, SEVERITIES, SEVERITY_LABEL, rate } from "@/lib/quality";
import { listDefects, listQuality } from "@/services/quality";
import { getRetestQueue } from "@/services/qualityFlow";
import { listMembers } from "@/services/si";
import { getQaView } from "@/services/workspace";
import type { Defect, DefectStatus, Severity } from "@/types/quality";

type Tab = "overview" | "retest" | "defects" | "coverage";
const TABS: Tab[] = ["overview", "retest", "defects", "coverage"];

function OpenDefect({ d, onClose, onSaved }: { d: Defect; onClose: () => void; onSaved: () => void }) {
  const members = useAsync(() => listMembers(d.project_id), [d.project_id]);
  if (!members.data) return null;
  return <DefectDialog projectId={d.project_id} id={d.id} members={members.data} canCreate={false} onClose={onClose} onSaved={onSaved} />;
}

function Overview({ projectId }: { projectId: string | null }) {
  const rows = useAsync(() => listQuality(), []);
  const qa = useAsync(() => getQaView(projectId), [projectId]);
  const shown = rows.data?.filter((r) => !projectId || r.id === projectId);
  const runs = qa.data?.runs.filter((r) => r.status !== "DONE") ?? [];
  return (
    <div className="space-y-5">
      <Panel title="수행할 테스트 차수" meta={qa.data && !qa.data.runs_are_mine ? <span className="text-small text-muted-foreground">진행 중인 차수</span> : undefined} bodyClassName="p-0">
        {qa.error ? (
          <Callout tone="danger" className="m-4">
            {qa.error.message}
          </Callout>
        ) : !qa.data ? (
          <Spinner className="m-4 size-4" />
        ) : runs.length === 0 ? (
          <p className="px-4 py-4 text-small text-muted-foreground">수행할 차수가 없습니다. 차수는 프로젝트 품질 탭에서 만듭니다.</p>
        ) : (
          <ul className="divide-y divide-border">
            {runs.map((r) => (
              <li key={r.id}>
                <Link href={`/quality/runs/${r.id}`} className="flex min-h-11 flex-wrap items-center gap-3 px-4 py-2 hover:bg-surface-muted">
                  <span className="font-mono text-small">{r.project_code}</span>
                  <span className="min-w-0 flex-1 truncate text-body">{r.name}</span>
                  <span className="text-small text-muted-foreground">
                    {r.status_label} · 수행 {rate(r.executed_rate)} · 통과 {rate(r.pass_rate)}
                  </span>
                  <ProgressBar value={Math.round((r.executed_rate ?? 0) * 100)} className="w-24" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <Panel title="프로젝트별 품질" bodyClassName="p-0">
        {rows.error && (
          <Callout tone="danger" className="m-4">
            {rows.error.message}
          </Callout>
        )}
        {!rows.data && !rows.error && <Spinner className="m-4 size-4" />}
        {shown && shown.length === 0 && <p className="px-4 py-4 text-small text-muted-foreground">프로젝트가 없습니다.</p>}
        {shown && shown.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-small">
              <thead>
                <tr className="border-b border-border text-left text-caption whitespace-nowrap text-muted-foreground">
                  <th className="px-4 py-2 font-medium">프로젝트</th>
                  <th className="px-2 py-2 text-right font-medium">대상 요구사항</th>
                  <th className="px-2 py-2 text-right font-medium">커버리지</th>
                  <th className="px-2 py-2 text-right font-medium">통과</th>
                  <th className="px-2 py-2 text-right font-medium">케이스</th>
                  <th className="px-4 py-2 text-right font-medium">미해결 결함</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2">
                      <Link href={`/projects/${r.id}?tab=quality`} className="hover:text-primary">
                        <span className="font-mono text-caption text-muted-foreground">{r.project_code}</span> {r.name}
                      </Link>
                    </td>
                    <td className="px-2 py-2 text-right tabular-nums">{r.counted}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{rate(r.coverage)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{rate(r.pass_rate)}</td>
                    <td className="px-2 py-2 text-right tabular-nums">{r.cases}</td>
                    <td className={cn("px-4 py-2 text-right tabular-nums", r.critical_open > 0 && "font-medium text-danger-text")}>
                      {r.open_defects}
                      {r.critical_open > 0 && ` (치명 ${r.critical_open})`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <p className="text-caption text-muted-foreground">커버리지 · 통과 비율의 대상은 승인 이후 상태(승인 · 진행 중 · 구현 완료 · 검증 완료)의 요구사항입니다.</p>
    </div>
  );
}

function Defects({ projectId }: { projectId: string | null }) {
  const rows = useAsync(() => listQuality(), []);
  const [status, setStatus] = useState<DefectStatus | "">("");
  const [severity, setSeverity] = useState<Severity | "">("");
  const [openOnly, setOpenOnly] = useState(true);
  const defects = useAsync(() => listDefects(projectId, { status, severity, open_only: openOnly && !status }), [projectId, status, severity, openOnly]);
  const [open, setOpen] = useState<Defect | null>(null);
  const code = (pid: string) => (
    <Link href={`/projects/${pid}?tab=quality`} className="hover:text-primary">
      {rows.data?.find((x) => x.id === pid)?.project_code ?? "…"}
    </Link>
  );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <NativeSelect aria-label="결함 상태" value={status} onChange={(e) => setStatus(e.target.value as DefectStatus | "")} className="w-32">
          <option value="">모든 상태</option>
          {DEFECT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {DEFECT_LABEL[s]}
            </option>
          ))}
        </NativeSelect>
        <NativeSelect aria-label="심각도" value={severity} onChange={(e) => setSeverity(e.target.value as Severity | "")} className="w-32">
          <option value="">모든 심각도</option>
          {SEVERITIES.map((s) => (
            <option key={s} value={s}>
              {SEVERITY_LABEL[s]}
            </option>
          ))}
        </NativeSelect>
        <label className="flex items-center gap-1.5 text-small">
          <input type="checkbox" checked={openOnly && !status} disabled={!!status} onChange={(e) => setOpenOnly(e.target.checked)} /> 미해결만
        </label>
      </div>
      {defects.error && <Callout tone="danger">{defects.error.message}</Callout>}
      {!defects.data && !defects.error && <Spinner className="size-4" />}
      {defects.data && defects.data.length === 0 && <EmptyState title="결함이 없습니다" />}
      {defects.data && defects.data.length > 0 && <DefectTable rows={defects.data} projectName={code} onOpen={setOpen} />}
      {open && <OpenDefect d={open} onClose={() => setOpen(null)} onSaved={defects.reload} />}
    </div>
  );
}

function Coverage({ projectId }: { projectId: string | null }) {
  const [picked, setPicked] = useState("");
  const pid = projectId ?? picked;
  return (
    <div className="space-y-4">
      {!projectId && (
        <FormField id="cov-project" label="프로젝트" hint="사이드바에서 프로젝트를 고르면 자동으로 정해집니다.">
          <ProjectSelect id="cov-project" value={picked} onChange={setPicked} emptyLabel="프로젝트 선택" />
        </FormField>
      )}
      {pid ? <CoverageList key={pid} projectId={pid} /> : <p className="text-small text-muted-foreground">프로젝트를 고르세요.</p>}
    </div>
  );
}

function QualityView() {
  const params = useSearchParams();
  const router = useRouter();
  const { current } = useCurrentProject();
  const pid = current?.id ?? null;
  const t = params.get("tab");
  const tab: Tab = TABS.includes(t as Tab) ? (t as Tab) : "overview";
  const [tick, setTick] = useState(0);
  const retest = useAsync(() => getRetestQueue(pid), [pid, tick]);
  const go = (next: Tab) => router.replace(next === "overview" ? "/quality" : `/quality?tab=${next}`, { scroll: false });
  return (
    <>
      <PageHeader
        title="테스트 · 품질"
        description={`${current ? `${current.name} · ` : "볼 수 있는 모든 프로젝트 · "}테스트 수행 · 재검증 · 결함 · 요구사항 커버리지. 케이스와 차수는 프로젝트 품질 탭에서 관리합니다.`}
      />
      <Tabs<Tab>
        label="테스트 · 품질"
        value={tab}
        onChange={go}
        className="mb-4"
        tabs={[
          { id: "overview", label: "개요" },
          { id: "retest", label: "재검증 대기", count: retest.data?.length },
          { id: "defects", label: "결함" },
          { id: "coverage", label: "커버리지" },
        ]}
      />
      {tab === "overview" && <Overview projectId={pid} />}
      {tab === "retest" && <RetestQueue projectId={pid} onChanged={() => setTick((n) => n + 1)} />}
      {tab === "defects" && <Defects projectId={pid} />}
      {tab === "coverage" && <Coverage projectId={pid} />}
    </>
  );
}

export default function QualityPage() {
  return (
    <Suspense fallback={<Spinner className="size-4" />}>
      <QualityView />
    </Suspense>
  );
}
