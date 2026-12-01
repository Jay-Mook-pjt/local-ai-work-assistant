"use client";

// PHASE 4 dashboard (DESIGN.md §9.3 대시보드, mockup docs/ui-renewal/mockup-shell-dashboard.html).
// Every number comes from GET /api/dashboard, GET /api/portfolio or the pending approvals list; each one links to
// the screen that lists the records behind it. Nothing is estimated here.

import { ArrowUpRight, CircleAlert, Clock, FileText, Plus, Sparkles, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { approvalHref, approvalLabel, pendingApprovals } from "@/components/layout/notifications";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import {
  Badge,
  Button,
  DataTable,
  EmptyState,
  ErrorState,
  ListSkeleton,
  MetricStrip,
  PageHeader,
  Panel,
  ProgressBar,
  ProvenanceTag,
  Skeleton,
  StatusBadge,
  Timeline,
  cn,
  type ColumnDef,
  type Metric,
  type Tone,
} from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { PROJECT_STATUS_KO } from "@/lib/dashboard";
import { percent, projectProgress, requiredActions, topRisks, upcoming, type ActionRow } from "@/lib/dashboardView";
import { JOB_STATUS_LABEL, formatBytes, formatDate, formatDateTime } from "@/lib/format";
import { getDashboard } from "@/services/meetings";
import { getPortfolio } from "@/services/si";
import type { DashboardSummary } from "@/types/meeting";
import type { PortfolioRow } from "@/types/si";

const RISK_TONE: Record<string, Tone> = { HIGH: "danger", MEDIUM: "warning", LOW: "info", UNDETERMINED: "neutral", NONE: "success" };
const PROJECT_TONE: Record<string, Tone> = { PLANNED: "neutral", IN_PROGRESS: "info", ON_HOLD: "warning", COMPLETED: "success", ARCHIVED: "outline" };
const short = (iso: string) => formatDate(iso).slice(5); // MM.DD

function More({ href, label = "전체 보기" }: { href: string; label?: string }) {
  return (
    <Link href={href} className="inline-flex items-center gap-0.5 text-small font-medium text-primary hover:underline">
      {label}
      <ArrowUpRight className="size-3.5" aria-hidden />
    </Link>
  );
}

function Row({ children, href, className }: { children: React.ReactNode; href?: string; className?: string }) {
  const cls = cn("flex min-h-11 items-center gap-3 px-4 py-2 text-body", href && "hover:bg-surface-muted", className);
  return href ? (
    <Link href={href} className={cls}>
      {children}
    </Link>
  ) : (
    <div className={cls}>{children}</div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-4 py-6 text-center text-small text-muted-foreground">{children}</p>;
}

// ---- metric strip ---------------------------------------------------------------------------------------------
function metrics(d: DashboardSummary, approvals: number | null): Metric[] {
  const o = d.overview;
  return [
    { label: "진행 중 프로젝트", value: o?.projects.in_progress ?? 0, sub: `전체 ${o?.projects.total ?? 0}개`, href: "/projects" },
    { label: "미완료 업무", value: d.open_action_items, sub: o ? `이번 주 마감 ${o.week.tasks_due}` : undefined, href: "/tasks" },
    { label: "지연 업무", value: o?.overdue_tasks ?? 0, sub: o?.overdue_tasks ? "마감이 지났습니다" : "마감 지난 업무 없음", href: "/tasks?overdue=1", tone: o?.overdue_tasks ? "danger" : "default" },
    { label: "승인 대기", value: approvals ?? "–", sub: "사람의 승인이 필요한 요청", tone: approvals ? "warning" : "default" },
    { label: "이번 주 회의", value: o?.week.meetings ?? 0, sub: `이번 달 ${d.meetings_this_month} · 전체 ${d.total_meetings}`, href: "/meetings" },
    { label: "AI 처리 중", value: d.processing, sub: d.processing ? "회의 분석 진행 중" : "대기 중인 작업 없음" },
  ];
}

// ---- required actions -----------------------------------------------------------------------------------------
function ActionIcon({ tone }: { tone: ActionRow["tone"] }) {
  const cls = { danger: "bg-danger-subtle text-danger-text", warning: "bg-warning-subtle text-warning-text", info: "bg-info-subtle text-info-text" }[tone];
  const Icon = tone === "info" ? FileText : tone === "danger" ? CircleAlert : TriangleAlert;
  return (
    <span aria-hidden className={cn("grid size-6 shrink-0 place-items-center rounded-full", cls)}>
      <Icon className="size-3.5" />
    </span>
  );
}

function RequiredActions({ d, portfolio, approvals }: { d: DashboardSummary; portfolio: Parameters<typeof requiredActions>[1]; approvals: Awaited<ReturnType<typeof pendingApprovals>> | undefined }) {
  const rows = requiredActions(d, portfolio);
  const pending = approvals ?? [];
  return (
    <Panel title="필요한 조치" meta={<ProvenanceTag source="record" />} bodyClassName="divide-y divide-border">
      {pending.slice(0, 4).map((a) => (
        <Row key={a.id} href={approvalHref(a)}>
          <ActionIcon tone="warning" />
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium">{a.title}</p>
            <p className="text-caption text-muted-foreground">
              {approvalLabel(a.kind)} · 승인 대기 · {formatDateTime(a.created_at)}
            </p>
          </div>
          <span className="text-small font-medium text-primary">검토</span>
        </Row>
      ))}
      {pending.length > 4 && <Row className="text-small text-muted-foreground">승인 대기 {pending.length - 4}건 더 — 상단 알림에서 모두 볼 수 있습니다.</Row>}
      {rows.map((r) => (
        <Row key={r.key} href={r.href}>
          <ActionIcon tone={r.tone} />
          <p className="min-w-0 flex-1 truncate">
            {r.label} <strong className="tabular font-semibold">{r.count}건</strong>
          </p>
          <ArrowUpRight className="size-4 text-muted-foreground" aria-hidden />
        </Row>
      ))}
      {!pending.length && !rows.length && <Empty>지금 처리할 항목이 없습니다.</Empty>}
    </Panel>
  );
}

// ---- projects -------------------------------------------------------------------------------------------------
const projectColumns: ColumnDef<PortfolioRow, unknown>[] = [
  {
    id: "name",
    header: "프로젝트",
    accessorFn: (r) => r.name,
    cell: (c) => (
      <span className="flex min-w-0 items-center gap-2">
        <span className="truncate font-medium">{c.row.original.name}</span>
        <span className="shrink-0 font-mono text-caption text-muted-foreground">{c.row.original.project_code}</span>
      </span>
    ),
  },
  {
    id: "status",
    header: "상태",
    accessorFn: (r) => r.status,
    cell: (c) => <StatusBadge status={c.row.original.status} label={PROJECT_STATUS_KO[c.row.original.status] ?? c.row.original.status} tone={PROJECT_TONE[c.row.original.status]} />,
  },
  {
    id: "progress",
    header: "진행",
    accessorFn: (r) => projectProgress(r).value ?? -1,
    meta: { width: "180px", headerTitle: "WBS가 있으면 WBS 진척률, 없으면 업무 완료율" },
    cell: (c) => {
      const p = projectProgress(c.row.original);
      return p.value === null ? (
        <span className="text-caption text-muted-foreground">측정할 업무 없음</span>
      ) : (
        <div className="flex items-center gap-2">
          <ProgressBar value={p.value} label={`${p.basis} 진행률`} className="w-28" tone={c.row.original.behind_schedule ? "warning" : "primary"} />
          <span className="text-caption text-muted-foreground">{p.basis}</span>
        </div>
      );
    },
  },
  {
    id: "remaining",
    header: "남은 기간",
    accessorFn: (r) => r.period?.remaining_days ?? 99_999,
    meta: { numeric: true },
    cell: (c) => {
      const p = c.row.original.period;
      return p ? <span className={cn(c.row.original.behind_schedule && "text-warning-text")}>D-{p.remaining_days}</span> : <span className="text-muted-foreground">–</span>;
    },
  },
  { id: "open", header: "미완료", accessorFn: (r) => r.tasks.open, meta: { numeric: true } },
  {
    id: "overdue",
    header: "지연",
    accessorFn: (r) => r.tasks.overdue,
    meta: { numeric: true },
    cell: (c) => <span className={cn(c.row.original.tasks.overdue > 0 && "font-medium text-danger-text")}>{c.row.original.tasks.overdue}</span>,
  },
  {
    id: "risk",
    header: "위험",
    accessorFn: (r) => r.risk.overall.level,
    cell: (c) => <StatusBadge status={c.row.original.risk.overall.level} label={c.row.original.risk.overall.label} tone={RISK_TONE[c.row.original.risk.overall.level]} />,
  },
  {
    id: "next",
    header: "다음 회의",
    accessorFn: (r) => r.next_meeting?.date ?? "",
    meta: { hideable: true },
    cell: (c) => (c.row.original.next_meeting ? <span className="tabular">{formatDate(c.row.original.next_meeting.date)}</span> : <span className="text-muted-foreground">–</span>),
  },
];

// ---- page -----------------------------------------------------------------------------------------------------
export default function DashboardPage() {
  const dash = useAsync(getDashboard, [], { pollMs: 3000, shouldPoll: (d) => !!d && d.processing > 0 });
  const portfolio = useAsync(() => getPortfolio(), []);
  const approvals = useAsync(pendingApprovals, []);
  const { current } = useCurrentProject();
  const d = dash.data;
  const o = d?.overview;
  const p = portfolio.data ?? null;
  const today = o?.today ?? p?.today ?? "";
  const rows = useMemo(() => (p?.projects ?? []).filter((r) => r.status !== "ARCHIVED"), [p]);
  const currentRow = current ? rows.find((r) => r.id === current.id) : undefined;
  const next = upcoming(p, today);
  const risks = topRisks(p);
  const router = useRouter();

  return (
    <>
      <PageHeader
        title="대시보드"
        description={today ? `기준 ${formatDate(today)} · 볼 수 있는 프로젝트 ${o?.projects.total ?? 0}개 · 숫자를 누르면 해당 목록으로 이동합니다` : "프로젝트·회의·업무 현황"}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/assistant">
                <Sparkles />
                AI에게 묻기
              </Link>
            </Button>
            <Button asChild variant="primary">
              <Link href="/meetings/new">
                <Plus />새 회의록
              </Link>
            </Button>
          </>
        }
      />

      {dash.error && !d ? (
        <Panel>
          <ErrorState message={dash.error.message} onRetry={dash.reload} />
        </Panel>
      ) : !d ? (
        <div className="space-y-6" aria-busy="true">
          <Skeleton className="h-[88px] w-full rounded-md" />
          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Panel>
              <ListSkeleton rows={4} />
            </Panel>
            <Panel>
              <ListSkeleton rows={4} />
            </Panel>
          </div>
        </div>
      ) : (
        <div className="space-y-6">
          <MetricStrip metrics={metrics(d, approvals.data ? approvals.data.length : null)} />

          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            {/* left: what needs attention, project status, risks */}
            <div className="min-w-0 space-y-6">
              <RequiredActions d={d} portfolio={p} approvals={approvals.data} />

              <section aria-labelledby="h-projects" className="min-w-0">
                <div className="mb-3 flex items-end gap-3">
                  <div className="min-w-0 flex-1">
                    <h2 id="h-projects" className="text-heading font-semibold">
                      프로젝트 현황
                    </h2>
                    <p className="text-small text-muted-foreground">진행은 WBS가 있으면 WBS 진척률, 없으면 업무 완료율입니다.</p>
                  </div>
                  <More href="/portfolio" label="포트폴리오" />
                </div>
                {portfolio.error ? (
                  <Panel>
                    <ErrorState message={portfolio.error.message} onRetry={portfolio.reload} />
                  </Panel>
                ) : (
                  <DataTable
                    columns={projectColumns}
                    data={rows}
                    getRowId={(r) => r.id}
                    onRowClick={(r) => router.push(`/projects/${r.id}`)}
                    activeRowId={current?.id}
                    loading={portfolio.loading && !p}
                    pageSize={rows.length > 25 ? 25 : 0}
                    caption="프로젝트 현황"
                    empty={{
                      title: "볼 수 있는 프로젝트가 없습니다",
                      action: (
                        <Button asChild size="sm">
                          <Link href="/projects">프로젝트 화면</Link>
                        </Button>
                      ),
                    }}
                  />
                )}
              </section>

              <Panel title="위험 · 이슈" actions={<More href="/issues" label="이슈" />} bodyClassName="divide-y divide-border">
                {risks.map((r) => (
                  <Row key={r.id} href={`/projects/${r.projectId}?tab=risks`}>
                    <StatusBadge status={r.level} label={r.levelLabel} tone={RISK_TONE[r.level]} />
                    <div className="min-w-0 flex-1">
                      <p className="flex min-w-0 items-baseline gap-1.5">
                        <span className="truncate">{r.summary}</span>
                        {r.count > 1 && <span className="tabular shrink-0 text-small text-muted-foreground">×{r.count}</span>}
                      </p>
                      <p className="text-caption text-muted-foreground">
                        {r.type} · {r.project} · 기록 기준
                      </p>
                    </div>
                  </Row>
                ))}
                {(o?.key_issues ?? []).slice(0, 5).map((x, i) => (
                  <Row key={`i${i}`} href={x.meeting_id ? `/meetings/${x.meeting_id}` : "/issues"}>
                    <ProvenanceTag source={x.kind === "CONFIRMED" ? "confirmed" : "minutes"} label={x.kind === "CONFIRMED" ? "확정 이슈" : "회의록 미결"} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate">{x.content}</p>
                      <p className="text-caption text-muted-foreground">
                        {[x.project_name, x.meeting_date && formatDate(x.meeting_date), x.meeting_title].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                  </Row>
                ))}
                {!risks.length && !o?.key_issues.length && <Empty>열린 위험 신호와 미결 이슈가 없습니다.</Empty>}
              </Panel>
            </div>

            {/* right: current project, dates, this week, AI jobs, meetings, decisions */}
            <div className="min-w-0 space-y-6">
              {currentRow && (
                <Panel
                  title="현재 프로젝트"
                  meta={<span className="truncate text-small text-muted-foreground">{currentRow.name}</span>}
                  actions={<More href={`/projects/${currentRow.id}`} label="열기" />}
                  bodyClassName="grid grid-cols-2 gap-x-4 gap-y-3 p-4 text-small"
                >
                  {(
                    [
                      ["남은 기간", currentRow.period ? `D-${currentRow.period.remaining_days} (경과 ${percent(currentRow.period.elapsed_rate) ?? 0}%)` : "–"],
                      ["진행", (() => { const v = projectProgress(currentRow); return v.value === null ? "–" : `${v.value}% (${v.basis})`; })()],
                      ["미완료 · 지연 업무", `${currentRow.tasks.open} · ${currentRow.tasks.overdue}`],
                      ["담당자 미정", `${currentRow.tasks.unassigned_open}건`],
                      ["산출물 (필수 완료)", `${currentRow.deliverables.required_done}/${currentRow.deliverables.required_total}`],
                      ["열린 결함 (치명)", `${currentRow.quality.open_defects} (${currentRow.quality.critical_open})`],
                    ] as [string, string][]
                  ).map(([k, v]) => (
                    <div key={k} className="min-w-0">
                      <p className="text-caption text-muted-foreground">{k}</p>
                      <p className="tabular truncate font-medium">{v}</p>
                    </div>
                  ))}
                </Panel>
              )}

              <Panel title="다가오는 일정" meta={<ProvenanceTag source="record" />} bodyClassName="p-4">
                {next.length ? (
                  <Timeline
                    items={next.map((u) => ({
                      id: u.id,
                      time: short(u.date),
                      title: (
                        <Link href={u.href} className="hover:underline">
                          {u.title}
                        </Link>
                      ),
                      meta: u.meta,
                      tone: u.tone,
                    }))}
                  />
                ) : (
                  <p className="text-small text-muted-foreground">예정된 회의나 종료일이 없습니다.</p>
                )}
              </Panel>

              {o && (
                <Panel title="이번 주" meta={<span className="tabular text-small text-muted-foreground">{short(o.week.start)} – {short(o.week.end)}</span>} bodyClassName="grid grid-cols-2 gap-px bg-border">
                  {(
                    [
                      ["회의", o.week.meetings, "/meetings"],
                      ["새로 나온 업무", o.week.tasks_raised, "/tasks"],
                      ["완료한 업무", o.week.tasks_completed, "/tasks"],
                      ["마감 예정", o.week.tasks_due, "/tasks"],
                      ["회의 결정사항", o.week.decisions, "/decisions"],
                    ] as [string, number, string][]
                  ).map(([k, v, href]) => (
                    <Link key={k} href={href} className="bg-surface px-4 py-2.5 last:col-span-2 hover:bg-surface-muted">
                      <p className="text-caption text-muted-foreground">{k}</p>
                      <p className="tabular text-heading font-semibold">{v}</p>
                    </Link>
                  ))}
                </Panel>
              )}

              {d.active_jobs.length > 0 && (
                <Panel title="AI 처리 중" bodyClassName="divide-y divide-border">
                  {d.active_jobs.map((j) => (
                    <Link key={j.id} href={`/meetings/${j.meeting_id}`} className="block space-y-1.5 px-4 py-3 hover:bg-surface-muted">
                      <div className="flex items-center justify-between gap-2">
                        <p className="truncate font-medium">{j.meeting_title}</p>
                        <StatusBadge status={j.status === "FAILED" ? "FAILED" : "RUNNING"} label={JOB_STATUS_LABEL[j.status]} />
                      </div>
                      <ProgressBar value={j.progress} tone={j.status === "FAILED" ? "danger" : "info"} label="처리 진행률" />
                      <p className={cn("text-caption", j.status === "FAILED" ? "text-danger-text" : "text-muted-foreground")}>{j.error ?? j.message}</p>
                    </Link>
                  ))}
                </Panel>
              )}

              <Panel title="최근 회의" actions={<More href="/meetings" />} bodyClassName="divide-y divide-border">
                {d.recent_meetings.slice(0, 5).map((m) => (
                  <Row key={m.id} href={`/meetings/${m.id}`}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{m.title}</p>
                      <p className="tabular text-caption text-muted-foreground">
                        {formatDate(m.meeting_date)}
                        {m.project?.name && ` · ${m.project.name}`}
                      </p>
                    </div>
                    <StatusBadge status={m.status} label={JOB_STATUS_LABEL[m.status]} />
                  </Row>
                ))}
                {!d.recent_meetings.length && (
                  <EmptyState
                    title="아직 회의가 없습니다"
                    action={
                      <Button asChild size="sm" variant="primary">
                        <Link href="/meetings/new">첫 회의록 만들기</Link>
                      </Button>
                    }
                  />
                )}
              </Panel>

              <Panel title="최근 결정사항" actions={<More href="/decisions" />} bodyClassName="divide-y divide-border">
                {(o?.recent_decisions ?? []).slice(0, 5).map((x, i) => (
                  <Row key={i} href={x.meeting_id ? `/meetings/${x.meeting_id}` : "/decisions"} className="items-start">
                    <div className="min-w-0 flex-1">
                      <p className="line-clamp-2">{x.content}</p>
                      <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-caption text-muted-foreground">
                        <ProvenanceTag source={x.kind === "CONFIRMED" ? "confirmed" : "minutes"} label={x.kind === "CONFIRMED" ? "확정" : "회의록 기준"} />
                        {[x.project_name, x.meeting_date && formatDate(x.meeting_date)].filter(Boolean).join(" · ")}
                      </p>
                    </div>
                  </Row>
                ))}
                {!o?.recent_decisions.length && <Empty>결정사항이 없습니다.</Empty>}
              </Panel>
            </div>
          </div>

          {o && (o.recent_reports.length > 0 || d.recent_documents.length > 0) && (
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel title="최근 보고서" actions={<More href="/reports" />} bodyClassName="divide-y divide-border">
                {o.recent_reports.slice(0, 5).map((r) => (
                  <Row key={r.id} href={`/reports/${r.id}`}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{r.title}</p>
                      <p className="text-caption text-muted-foreground">
                        {r.kind_label}
                        {r.current_version > 0 && ` · v${r.current_version}`} · {formatDateTime(r.updated_at)}
                      </p>
                    </div>
                    {r.generation === "PENDING" ? (
                      <Badge tone="info" dot>
                        작성 중
                      </Badge>
                    ) : r.status === "FINAL" ? (
                      <Badge tone="success" dot>
                        확정
                      </Badge>
                    ) : (
                      <Badge tone="neutral" dot>
                        초안
                      </Badge>
                    )}
                  </Row>
                ))}
                {!o.recent_reports.length && <Empty>아직 보고서가 없습니다.</Empty>}
              </Panel>
              <Panel title="최근 회의록 문서" bodyClassName="divide-y divide-border">
                {d.recent_documents.slice(0, 5).map((doc, i) => (
                  <Row key={`${doc.meeting_id}-${doc.filename}-${i}`} href={`/meetings/${doc.meeting_id}?tab=documents`}>
                    <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{doc.filename}</p>
                      <p className="text-caption text-muted-foreground">
                        {formatDateTime(doc.created_at)} · {formatBytes(doc.size_bytes)}
                      </p>
                    </div>
                  </Row>
                ))}
                {!d.recent_documents.length && <Empty>생성된 문서가 없습니다.</Empty>}
              </Panel>
            </div>
          )}

          {dash.error && (
            <p className="flex items-center gap-1.5 text-caption text-warning-text">
              <Clock className="size-3.5" aria-hidden />
              최신 정보를 불러오지 못해 이전 값을 보여 주고 있습니다: {dash.error.message}
            </p>
          )}
        </div>
      )}
    </>
  );
}
