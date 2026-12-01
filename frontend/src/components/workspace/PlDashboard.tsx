"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { Badge, Button, DataTable, MetricStrip, PageHeader, Panel, ProgressBar, cn, type ColumnDef, type Metric } from "@/components/ui";
import { DashboardError, DashboardLoading, Due, Empty, More, Row, scopeText } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { percent } from "@/lib/dashboardView";
import { getPlView } from "@/services/workspace";
import type { PlView } from "@/types/workspace";

// Role-based workspace PHASE 3 — PL dashboard, PHASE0-analysis.md §7.2. GET /api/workspace/pl: WBS progress, team
// load per member (open / in progress / due this week / overdue WBS, open defects), the next two weeks, serious
// defects, deliverables in review, running tests.

type Member = PlView["team"][number];

const num = (v: number, warn = false) => <span className={cn("tabular", v > 0 && warn && "font-semibold text-danger-text", v === 0 && "text-muted-foreground")}>{v}</span>;

const teamColumns: ColumnDef<Member, unknown>[] = [
  {
    id: "name",
    header: "팀원",
    accessorFn: (m) => m.name,
    meta: { mobileTitle: true },
    cell: (c) => (
      <div className="min-w-0 py-1.5">
        <p className="truncate font-medium">{c.row.original.name}</p>
        <p className="truncate text-caption text-muted-foreground">
          {c.row.original.roles.join(", ")} · {c.row.original.projects.join(", ")}
        </p>
      </div>
    ),
  },
  { id: "open", header: "미완료 WBS", accessorFn: (m) => m.open, meta: { numeric: true }, cell: (c) => num(c.row.original.open) },
  { id: "progress", header: "진행 중", accessorFn: (m) => m.in_progress, meta: { numeric: true }, cell: (c) => num(c.row.original.in_progress) },
  { id: "week", header: "이번 주 마감", accessorFn: (m) => m.due_week, meta: { numeric: true }, cell: (c) => num(c.row.original.due_week) },
  { id: "overdue", header: "지연", accessorFn: (m) => m.overdue, meta: { numeric: true }, cell: (c) => num(c.row.original.overdue, true) },
  { id: "defects", header: "열린 결함", accessorFn: (m) => m.defects, meta: { numeric: true }, cell: (c) => num(c.row.original.defects) },
];

function metrics(d: PlView): Metric[] {
  const m = d.metrics;
  return [
    { label: "WBS 진척률", value: m.progress === null ? "–" : `${percent(m.progress)}%`, sub: m.wbs_total ? `작업 ${m.wbs_total}개 가중 평균` : "WBS 없음" },
    { label: "지연 WBS", value: m.overdue, tone: m.overdue ? "danger" : "default" },
    { label: "미배정 WBS", value: m.unassigned, tone: m.unassigned ? "warning" : "default", sub: "담당자 없음" },
    { label: "이번 주 마감", value: m.due_week },
    { label: "검토 대기 산출물", value: m.reviews },
    { label: "열린 결함", value: m.defects, sub: m.critical ? `치명 ${m.critical}건` : "치명 없음", tone: m.critical ? "danger" : "default" },
  ];
}

export function PlDashboard() {
  const { current } = useCurrentProject();
  const view = useAsync(() => getPlView(current?.id), [current?.id]);
  const d = view.data;

  return (
    <>
      <PageHeader
        title="PL 업무 공간"
        description={`${scopeText(d?.today, d?.projects, current)} · 팀 업무 부하 · 개발 일정 · 기술 이슈`}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/assistant">
                <Sparkles />
                AI에게 묻기
              </Link>
            </Button>
            {current && (
              <Button asChild variant="primary">
                <Link href={`/projects/${current.id}?tab=wbs`}>업무 배정</Link>
              </Button>
            )}
          </>
        }
      />
      {view.error && !d ? (
        <DashboardError message={view.error.message} onRetry={view.reload} />
      ) : !d ? (
        <DashboardLoading />
      ) : (
        <div className="space-y-6">
          <MetricStrip metrics={metrics(d)} />
          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-6">
              <section aria-labelledby="h-team" className="min-w-0">
                <div className="mb-3">
                  <h2 id="h-team" className="text-heading font-semibold">
                    팀원별 업무 부하
                  </h2>
                  <p className="text-small text-muted-foreground">WBS 담당자 · 결함 담당자 기준. 지연이 많은 팀원부터.</p>
                </div>
                <DataTable columns={teamColumns} data={d.team} getRowId={(m) => m.user_id} pageSize={0} caption="팀원별 업무 부하" empty={{ title: "프로젝트 구성원이 없습니다" }} />
              </section>
              <Panel title="개발 일정" meta={<span className="text-small text-muted-foreground">미완료 WBS · 2주 안 마감</span>} bodyClassName="divide-y divide-border p-0">
                {d.schedule.map((w) => (
                  <Row key={w.id} href={w.href}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate">{w.title}</p>
                      <p className="truncate text-caption text-muted-foreground">
                        <span className="font-mono">{w.project_code}</span> · {w.assignee ?? "담당자 없음"} · {w.status_label}
                      </p>
                    </div>
                    <ProgressBar value={w.progress} className="hidden w-28 shrink-0 sm:flex" label={`${w.title} 진척`} />
                    <span className="w-16 shrink-0 text-right">
                      <Due due={w.planned_end} today={d.today} />
                    </span>
                  </Row>
                ))}
                {!d.schedule.length && <Empty>2주 안에 마감되는 미완료 WBS가 없습니다.</Empty>}
              </Panel>
            </div>
            <div className="min-w-0 space-y-6">
              <Panel title="기술 이슈" meta={<span className="text-small text-muted-foreground">중대 이상 열린 결함</span>} bodyClassName="divide-y divide-border p-0">
                {d.issues.map((x) => (
                  <Row key={x.id} href={x.href}>
                    <Badge tone={x.severity === "CRITICAL" ? "danger" : "warning"}>{x.severity_label}</Badge>
                    <div className="min-w-0 flex-1">
                      <p className="truncate">{x.title}</p>
                      <p className="truncate text-caption text-muted-foreground">
                        {x.project_code} · {x.status_label} · {x.assignee ?? "담당자 없음"}
                      </p>
                    </div>
                  </Row>
                ))}
                {!d.issues.length && <Empty>중대 이상 열린 결함이 없습니다.</Empty>}
              </Panel>
              <Panel title="검토 대기 산출물" actions={<More href="/deliverables" label="산출물" />} bodyClassName="divide-y divide-border p-0">
                {d.reviews.map((r) => (
                  <Row key={r.id} href={r.href}>
                    <span className="min-w-0 flex-1 truncate">{r.title}</span>
                    <span className="truncate text-caption text-muted-foreground">{r.reviewer ?? r.approver ?? ""}</span>
                  </Row>
                ))}
                {!d.reviews.length && <Empty>검토 중인 산출물이 없습니다.</Empty>}
              </Panel>
              <Panel title="테스트 진행" bodyClassName="divide-y divide-border p-0">
                {d.tests.map((t) => (
                  <Row key={t.id} href={t.href}>
                    <span className="min-w-0 flex-1 truncate">{t.name}</span>
                    <span className="tabular text-small text-muted-foreground">
                      통과 {t.pass_rate === null ? "–" : `${percent(t.pass_rate)}%`} · 미수행 {t.counts.NOT_RUN}
                    </span>
                  </Row>
                ))}
                {!d.tests.length && <Empty>진행 중인 테스트 차수가 없습니다.</Empty>}
              </Panel>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
