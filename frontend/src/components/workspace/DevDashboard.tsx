"use client";

import { CalendarDays, ListChecks, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { Badge, Button, MetricStrip, PageHeader, Panel, ProgressBar, ProvenanceTag, StatusBadge, Tabs, type Metric } from "@/components/ui";
import { AttentionList, DashboardError, DashboardLoading, Due, Empty, Row, scopeText } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { KIND_LABEL, filterItems, weekEnd, type ItemFilter } from "@/lib/workspaceView";
import { getDeveloperView } from "@/services/workspace";
import type { DevView } from "@/types/workspace";

// Role-based workspace PHASE 3 — developer (and project member) dashboard, PHASE0-analysis.md §7.3.
// GET /api/workspace/developer: my open WBS items, defects and meeting tasks across the visible projects (or the
// sidebar's project). Every number is a count of those records; "확인 필요" is rule-based, not AI.

function metrics(d: DevView): Metric[] {
  const m = d.metrics;
  return [
    { label: "오늘 마감", value: m.today, sub: `내 미완료 업무 ${m.total}건` },
    { label: "진행 중", value: m.in_progress },
    { label: "이번 주 마감", value: m.due_week },
    { label: "지연", value: m.overdue, tone: m.overdue ? "danger" : "default", sub: m.overdue ? "마감이 지났습니다" : "지연 없음" },
    { label: "나에게 온 결함", value: m.defects, sub: "조치 전·재발생" },
    { label: "검토 요청", value: m.reviews, sub: "산출물 검토·승인" },
  ];
}

export function DevDashboard({ member = false, personal = false }: { member?: boolean; personal?: boolean }) {
  const { current } = useCurrentProject();
  const view = useAsync(() => getDeveloperView(current?.id), [current?.id]);
  const d = view.data;
  const [filter, setFilter] = useState<ItemFilter>("all");
  const today = d?.today ?? "";
  const items = d ? filterItems(d.items, filter, today, weekEnd(today)) : [];

  return (
    <>
      <PageHeader
        title="내 업무 공간"
        description={`${scopeText(d?.today, d?.projects, current)} · ${personal ? "" : `${member ? "구성원" : "개발자"} 업무 공간 · `}나에게 배정된 일만 모았습니다`}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/assistant">
                <Sparkles />
                AI에게 묻기
              </Link>
            </Button>
            <Button asChild variant="primary">
              <Link href="/me/tasks">
                <ListChecks />내 업무 전체
              </Link>
            </Button>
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
            <Panel
              title="내 업무"
              meta={<span className="text-small text-muted-foreground">WBS · 결함 · 회의 업무, 지연 → 마감 순</span>}
              bodyClassName="p-0"
              className="min-w-0"
            >
              <div className="border-b border-border px-4 pt-1">
                <Tabs
                  label="내 업무 거르기"
                  value={filter}
                  onChange={setFilter}
                  tabs={[
                    { id: "all", label: "전체", count: d.items.length },
                    { id: "overdue", label: "지연", count: d.metrics.overdue },
                    { id: "week", label: "이번 주", count: d.metrics.due_week },
                    { id: "progress", label: "진행 중", count: d.metrics.in_progress },
                  ]}
                />
              </div>
              <div className="divide-y divide-border">
                {items.map((i) => (
                  <Row key={`${i.kind}-${i.id}`} href={i.href}>
                    <Badge tone="outline" className="w-16 shrink-0 justify-center">
                      {KIND_LABEL[i.kind]}
                    </Badge>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium">{i.title}</p>
                      <p className="flex flex-wrap items-center gap-x-2 text-caption text-muted-foreground">
                        <span className="font-mono">{i.project_code}</span>
                        {i.severity_label && <span>심각도 {i.severity_label}</span>}
                        {i.by_name && <span>회의록 담당자 이름 기준</span>}
                      </p>
                    </div>
                    {i.kind === "WBS" && i.progress !== undefined && <ProgressBar value={i.progress} className="hidden w-28 shrink-0 sm:flex" label={`${i.title} 진척`} />}
                    {i.status_label && <StatusBadge status={i.status} label={i.status_label} className="hidden shrink-0 sm:inline-flex" />}
                    <span className="w-16 shrink-0 text-right">
                      <Due due={i.due} today={today} />
                    </span>
                  </Row>
                ))}
                {!items.length && <Empty>{d.items.length ? "이 조건에 맞는 업무가 없습니다." : "나에게 배정된 미완료 업무가 없습니다."}</Empty>}
              </div>
            </Panel>

            <div className="min-w-0 space-y-6">
              <Panel title="확인 필요" meta={<ProvenanceTag source="record" label="기록 기준" />} bodyClassName="divide-y divide-border p-0">
                <AttentionList items={d.attention} empty="지금 확인할 항목이 없습니다." />
              </Panel>
              <Panel title="바뀐 요구사항" meta={<span className="text-small text-muted-foreground">내 업무와 연결 · 14일</span>} bodyClassName="divide-y divide-border p-0">
                {d.requirement_changes.map((r) => (
                  <Row key={r.id} href={r.href}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate">
                        <span className="font-mono text-small text-muted-foreground">{r.code}</span> {r.title}
                      </p>
                      <p className="truncate text-caption text-muted-foreground">
                        v{r.version} · {r.changed_at ? formatDate(r.changed_at) : ""} · 연결: {r.via.join(", ")}
                      </p>
                    </div>
                  </Row>
                ))}
                {!d.requirement_changes.length && <Empty>최근 바뀐 연결 요구사항이 없습니다.</Empty>}
              </Panel>
              {!member && (
                <Panel title="검토 요청" bodyClassName="divide-y divide-border p-0">
                  {d.reviews.map((r) => (
                    <Row key={r.id} href={r.href}>
                      <Badge tone="info">{r.role}</Badge>
                      <span className="min-w-0 flex-1 truncate">{r.title}</span>
                      <span className="font-mono text-caption text-muted-foreground">{r.project_code}</span>
                    </Row>
                  ))}
                  {!d.reviews.length && <Empty>나에게 온 검토 요청이 없습니다.</Empty>}
                </Panel>
              )}
              <Panel title="최근 활동" meta={<span className="text-small text-muted-foreground">내가 바꾼 기록</span>} bodyClassName="divide-y divide-border p-0">
                {d.activity.map((a, n) => (
                  <Row key={n}>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-small">
                        {a.what}
                        {a.new ? ` → ${a.new}` : ""}
                      </p>
                      <p className="text-caption text-muted-foreground">
                        {a.project_code}
                        {a.at ? ` · ${formatDateTime(a.at)}` : ""}
                      </p>
                    </div>
                  </Row>
                ))}
                {!d.activity.length && <Empty>최근에 바꾼 기록이 없습니다.</Empty>}
              </Panel>
              <Panel title="빠른 실행" bodyClassName="flex flex-wrap gap-2">
                <Button asChild variant="secondary" size="sm">
                  <Link href="/me/schedule">
                    <CalendarDays />내 일정
                  </Link>
                </Button>
                <Button asChild variant="secondary" size="sm">
                  <Link href={current ? `/projects/${current.id}?tab=quality` : "/quality"}>결함 등록</Link>
                </Button>
                <Button asChild variant="secondary" size="sm">
                  <Link href="/meetings/new">새 회의록</Link>
                </Button>
              </Panel>
              <Panel title="최근 결정사항" meta={<span className="text-small text-muted-foreground">확정 · 14일</span>} bodyClassName="divide-y divide-border p-0">
                {d.decisions.map((x) => (
                  <Row key={x.id} href={x.href}>
                    <div className="min-w-0 flex-1">
                      <p className="line-clamp-2">{x.text}</p>
                      <p className="text-caption text-muted-foreground">
                        {x.project_code}
                        {x.date ? ` · ${formatDate(x.date)}` : ""}
                      </p>
                    </div>
                  </Row>
                ))}
                {!d.decisions.length && <Empty>최근 14일 동안 확정된 결정이 없습니다.</Empty>}
              </Panel>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
