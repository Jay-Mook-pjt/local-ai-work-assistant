"use client";

// Role-based workspace PHASE 5 — one work item (WBS · 회의 업무 · 결함 · 테스트 차수) on one screen: overview, related records
// (traceability links incl. documents), tests and defects, the record (work logs + change history) and the AI panel.
// GET /api/work/{kind}/{id}; a project the user cannot see answers 404.

import Link from "next/link";
import { useParams } from "next/navigation";
import { Suspense, useState } from "react";
import { LinkPanel } from "@/components/si/LinkPanel";
import { Badge, Button, EmptyState, PageHeader, Panel, ProgressBar, StatusBadge, Tabs } from "@/components/ui";
import { AiPanel } from "@/components/workspace/AiPanel";
import { MoveMenu } from "@/components/workspace/MoveMenu";
import { DashboardError, DashboardLoading, Due } from "@/components/workspace/parts";
import { WorkTimeline } from "@/components/workspace/WorkTimeline";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { groupLinks, isWorkKind } from "@/lib/workDetail";
import { PRIORITY_LABEL } from "@/lib/workspaceView";
import { getWorkDetail } from "@/services/work";
import type { WorkDetail } from "@/types/work";
import type { WorkItem } from "@/types/workspace";

type Tab = "overview" | "related" | "tests" | "record";

const RESULT_TONE = { PASS: "success", FAIL: "danger", BLOCKED: "warning", NOT_RUN: "neutral" } as const;

function Overview({ d }: { d: WorkDetail }) {
  const rows: { label: string; value: React.ReactNode }[] = [
    { label: "프로젝트", value: `${d.project.code} · ${d.project.name}` },
    { label: "담당", value: d.assignee ? `${d.assignee}${d.by_name ? " (회의록 이름 기준)" : ""}` : "없음" },
    { label: "일정", value: d.start || d.due ? `${d.start ? formatDate(d.start) : "–"} ~ ${d.due ? formatDate(d.due) : "–"}` : "없음" },
  ];
  if (d.progress != null) rows.push({ label: "진척", value: <ProgressBar value={d.progress} label={`${d.progress}%`} className="max-w-60" /> });
  if (d.priority) rows.push({ label: "우선순위", value: PRIORITY_LABEL[d.priority] ?? d.priority });
  if (d.severity_label) rows.push({ label: "심각도", value: d.severity_label });
  for (const f of d.facts) rows.push({ label: f.label, value: f.href ? <Link href={f.href} className="text-primary hover:underline">{f.value}</Link> : f.value });
  return (
    <div className="space-y-5">
      <section>
        <h2 className="mb-1.5 text-small font-semibold text-foreground-secondary">설명</h2>
        {d.description ? <p className="text-body break-words whitespace-pre-wrap">{d.description}</p> : <p className="text-small text-muted-foreground">설명이 없습니다.</p>}
      </section>
      <dl className="grid gap-x-6 gap-y-2.5 sm:grid-cols-[8rem_1fr]">
        {rows.map((r) => (
          <div key={r.label} className="contents">
            <dt className="text-small text-muted-foreground">{r.label}</dt>
            <dd className="min-w-0 text-body break-words whitespace-pre-wrap">{r.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Related({ d, onChanged }: { d: WorkDetail; onChanged: () => void }) {
  const [manage, setManage] = useState(false);
  const groups = groupLinks(d.links);
  if (!d.trace_type) return <p className="text-small text-muted-foreground">테스트 차수는 연결 대상이 아닙니다. 차수의 케이스와 결함은 &lsquo;테스트 · 결함&rsquo; 탭에서 보세요.</p>;
  return (
    <div className="space-y-5">
      {groups.length === 0 ? (
        <EmptyState title="연결된 자료가 없습니다" description="요구사항·회의·설계 문서와 연결하면 이 화면과 AI 패널에서 함께 볼 수 있습니다." />
      ) : (
        groups.map((g) => (
          <section key={g.key}>
            <h2 className="mb-1.5 text-small font-semibold text-foreground-secondary">{g.label}</h2>
            <ul className="divide-y divide-border rounded-md border border-border">
              {g.items.map((l, i) => (
                <li key={l.id ?? `${g.key}-${i}`} className="flex min-h-11 flex-wrap items-center gap-2 px-3 py-2">
                  <Badge tone="outline" title={l.direction === "out" ? "이 업무 → 대상" : "대상 → 이 업무"}>
                    {l.direction === "out" ? "→" : "←"} {l.relation_label}
                  </Badge>
                  <span className="text-caption text-muted-foreground">{l.other.type_label}</span>
                  {l.other.href ? (
                    <Link href={l.other.href} className="min-w-0 flex-1 truncate text-body hover:text-primary">
                      {l.other.label}
                    </Link>
                  ) : (
                    <span className="min-w-0 flex-1 truncate text-body">{l.other.label}</span>
                  )}
                  {l.approval_status === "PROPOSED" ? <Badge tone="ai">제안 · 확정 전</Badge> : l.origin === "SYSTEM" && <span className="text-caption text-muted-foreground">기존 기록</span>}
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
      {d.can.link && (
        <section className="space-y-2">
          <Button variant="secondary" size="sm" onClick={() => setManage((v) => !v)} aria-expanded={manage}>
            {manage ? "연결 관리 닫기" : "연결 추가 · 삭제"}
          </Button>
          {manage && (
            <div className="rounded-md border border-border p-3">
              <LinkPanel projectId={d.project.id} type={d.trace_type} id={d.id} canCreate onChanged={onChanged} />
              <p className="mt-2 text-caption text-muted-foreground">설계 문서는 대상 유형 &lsquo;문서&rsquo;에서 고릅니다(이 프로젝트에 올린 문서만). AI가 제안한 연결은 PM·PL이 확정합니다.</p>
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function Tests({ d }: { d: WorkDetail }) {
  const { cases, defects, counts } = d.tests;
  if (!cases.length && !defects.length)
    return <EmptyState title="관련 테스트와 결함이 없습니다" description="이 업무가 구현하는 요구사항에 테스트 케이스가 연결되면 여기에 나옵니다." />;
  return (
    <div className="space-y-5">
      {cases.length > 0 && (
        <section>
          <h2 className="mb-1.5 flex flex-wrap items-center gap-2 text-small font-semibold text-foreground-secondary">
            테스트 케이스 {cases.length}
            <span className="font-normal text-muted-foreground">
              통과 {counts.PASS} · 실패 {counts.FAIL} · 차단 {counts.BLOCKED} · 실행 전 {counts.NOT_RUN}
            </span>
          </h2>
          <ul className="divide-y divide-border rounded-md border border-border">
            {cases.map((c) => (
              <li key={c.id} className="flex min-h-11 flex-wrap items-center gap-2 px-3 py-2">
                <span className="font-mono text-small">{c.code}</span>
                <Link href={c.href} className="min-w-0 flex-1 truncate text-body hover:text-primary">
                  {c.title}
                </Link>
                <span className="text-caption text-muted-foreground">{c.via.join(", ")}</span>
                <StatusBadge status={c.result ?? "NOT_RUN"} label={c.result_label} tone={RESULT_TONE[c.result ?? "NOT_RUN"]} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {defects.length > 0 && (
        <section>
          <h2 className="mb-1.5 text-small font-semibold text-foreground-secondary">결함 {defects.length}</h2>
          <ul className="divide-y divide-border rounded-md border border-border">
            {defects.map((x) => (
              <li key={x.id} className="flex min-h-11 flex-wrap items-center gap-2 px-3 py-2">
                <span className="font-mono text-small">{x.code}</span>
                <Link href={x.href} className="min-w-0 flex-1 truncate text-body hover:text-primary">
                  {x.title}
                </Link>
                <span className="text-caption text-muted-foreground">{x.via.join(", ")}</span>
                <Badge tone={x.severity === "CRITICAL" ? "danger" : "neutral"}>{x.severity_label}</Badge>
                <StatusBadge status={x.status} label={x.status_label} tone={x.open ? "warning" : "success"} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Detail({ d, reload }: { d: WorkDetail; reload: () => void }) {
  const [tab, setTab] = useState<Tab>("overview");
  const asItem = { kind: d.kind, id: d.id, title: d.title, status: d.status, status_label: d.status_label, moves: d.moves } as WorkItem;
  const logs = d.timeline.filter((e) => e.type === "LOG").length;
  return (
    <>
      <PageHeader
        back={{ href: "/me/tasks", label: "내 업무" }}
        title={d.title}
        meta={
          <>
            <Badge tone="outline">{d.kind_label}</Badge>
            {d.moves.length === 0 && <StatusBadge status={d.status} label={d.status_label} />}
            {d.overdue && d.due && <Due due={d.due} today={new Date().toISOString().slice(0, 10)} />}
          </>
        }
        description={`${d.project.code} · ${d.project.name}${d.assignee ? ` · 담당 ${d.assignee}` : ""}${d.due ? ` · 마감 ${formatDate(d.due)}` : ""}`}
        actions={
          <>
            <MoveMenu item={asItem} onMoved={reload} />
            {d.kind === "TEST" && (
              <Link href={`/quality/runs/${d.id}`} className="text-small font-medium text-primary hover:underline">
                테스트 수행
              </Link>
            )}
            <Link href={d.source_href} className="text-small font-medium text-primary hover:underline">
              원래 화면에서 보기
            </Link>
          </>
        }
      />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22.5rem]">
        <div className="min-w-0 space-y-4">
          <Tabs<Tab>
            label="업무 상세"
            value={tab}
            onChange={setTab}
            tabs={[
              { id: "overview", label: "개요" },
              { id: "related", label: "관련 자료", count: d.links.filter((l) => l.approval_status !== "REJECTED").length },
              { id: "tests", label: "테스트 · 결함", count: d.tests.cases.length + d.tests.defects.length },
              { id: "record", label: "기록", count: logs },
            ]}
          />
          <Panel bodyClassName="p-4">
            {tab === "overview" && <Overview d={d} />}
            {tab === "related" && <Related d={d} onChanged={reload} />}
            {tab === "tests" && <Tests d={d} />}
            {tab === "record" && <WorkTimeline kind={d.kind} id={d.id} entries={d.timeline} canWrite={d.can.log} onChanged={reload} />}
          </Panel>
        </div>
        <aside className="min-w-0 lg:sticky lg:top-16">
          <AiPanel kind={d.kind} id={d.id} />
        </aside>
      </div>
    </>
  );
}

function WorkDetailView() {
  const { kind, id } = useParams<{ kind: string; id: string }>();
  const valid = isWorkKind(kind) && /^[0-9a-f]{32}$/.test(id);
  const data = useAsync(() => (valid ? getWorkDetail(kind, id) : Promise.reject(new Error("업무를 찾을 수 없습니다."))), [kind, id]);
  if (data.error && !data.data) return <DashboardError message={data.error.message} onRetry={data.reload} />;
  if (!data.data) return <DashboardLoading />;
  return <Detail d={data.data} reload={data.reload} />;
}

export default function WorkDetailPage() {
  return (
    <Suspense fallback={<DashboardLoading />}>
      <WorkDetailView />
    </Suspense>
  );
}
