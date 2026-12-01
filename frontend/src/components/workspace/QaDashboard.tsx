"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { Badge, Button, MetricStrip, PageHeader, Panel, SegmentedBar, StatusBadge, type Metric } from "@/components/ui";
import { DashboardError, DashboardLoading, Empty, More, Row, scopeText } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { percent } from "@/lib/dashboardView";
import { getQaView } from "@/services/workspace";
import type { QaView } from "@/types/workspace";

// Role-based workspace PHASE 3 — QA / tester dashboard, PHASE0-analysis.md §7.4. GET /api/workspace/qa: active test
// runs (mine, or the project's when I own none), defects waiting for re-test, requirements without a test case.

const pct = (v: number | null) => (v === null ? "–" : `${percent(v)}%`);

function metrics(d: QaView): Metric[] {
  const m = d.metrics;
  return [
    { label: d.runs_are_mine ? "내 테스트 차수" : "진행 중 테스트 차수", value: m.runs, sub: d.runs_are_mine ? "완료 전" : "내 담당 차수 없음" },
    { label: "미수행 케이스", value: m.not_run },
    { label: "통과율", value: pct(m.pass_rate), sub: m.pass_rate === null ? "수행 기록 없음" : "차수 최신 결과 기준" },
    { label: "실패 · 차단", value: m.failed, tone: m.failed ? "warning" : "default" },
    { label: "재검증 대기 결함", value: m.retest, tone: m.retest ? "warning" : "default", sub: "조치 완료 → 확인 필요" },
    { label: "요구사항 커버리지", value: pct(m.coverage), sub: m.requirements_counted ? `승인 이후 요구사항 ${m.requirements_counted}건` : "대상 요구사항 없음" },
  ];
}

export function QaDashboard() {
  const { current } = useCurrentProject();
  const view = useAsync(() => getQaView(current?.id), [current?.id]);
  const d = view.data;

  return (
    <>
      <PageHeader
        title="테스트 업무 공간"
        description={`${scopeText(d?.today, d?.projects, current)} · 테스트 차수 · 결함 재검증 · 커버리지`}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link href="/assistant">
                <Sparkles />
                AI에게 묻기
              </Link>
            </Button>
            <Button asChild variant="primary">
              <Link href={current ? `/projects/${current.id}?tab=quality` : "/quality"}>결과 기록</Link>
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
            <Panel title={d.runs_are_mine ? "내 테스트 차수" : "진행 중인 테스트 차수"} actions={<More href="/quality" label="테스트 · 품질" />} bodyClassName="divide-y divide-border p-0" className="min-w-0">
              {d.runs.map((r) => (
                <Row key={r.id} href={r.href} className="flex-wrap sm:flex-nowrap">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-medium">{r.name}</p>
                    <p className="text-caption text-muted-foreground">
                      <span className="font-mono">{r.project_code}</span> · 케이스 {r.counts.total} · 수행 {pct(r.executed_rate)} · 통과 {pct(r.pass_rate)}
                    </p>
                  </div>
                  <SegmentedBar
                    className="w-40 shrink-0"
                    label={`${r.name} 결과`}
                    segments={[
                      { value: r.counts.PASS, tone: "success", label: "통과" },
                      { value: r.counts.FAIL, tone: "danger", label: "실패" },
                      { value: r.counts.BLOCKED, tone: "warning", label: "차단" },
                      { value: r.counts.NOT_RUN, tone: "neutral", label: "미수행" },
                    ]}
                  />
                  <StatusBadge status={r.status} label={r.status_label} className="shrink-0" />
                </Row>
              ))}
              {!d.runs.length && <Empty>진행 중인 테스트 차수가 없습니다.</Empty>}
            </Panel>
            <div className="min-w-0 space-y-6">
              <Panel title="재검증 대기 결함" bodyClassName="divide-y divide-border p-0">
                {d.retest.map((x) => (
                  <Row key={x.id} href={x.href}>
                    <Badge tone={x.severity === "CRITICAL" ? "danger" : x.severity === "MAJOR" ? "warning" : "neutral"}>{x.severity_label}</Badge>
                    <span className="min-w-0 flex-1 truncate">{x.title}</span>
                    <span className="font-mono text-caption text-muted-foreground">{x.project_code}</span>
                  </Row>
                ))}
                {!d.retest.length && <Empty>재검증을 기다리는 결함이 없습니다.</Empty>}
              </Panel>
              <Panel
                title="테스트 케이스 없는 요구사항"
                meta={d.uncovered_total > d.uncovered.length ? <span className="text-small text-muted-foreground">{d.uncovered_total}건 중 {d.uncovered.length}건</span> : undefined}
                bodyClassName="divide-y divide-border p-0"
              >
                {d.uncovered.map((r) => (
                  <Row key={r.id} href={r.href}>
                    <span className="font-mono text-small text-muted-foreground">{r.code}</span>
                    <span className="min-w-0 flex-1 truncate">{r.title}</span>
                    <span className="font-mono text-caption text-muted-foreground">{r.project_code}</span>
                  </Row>
                ))}
                {!d.uncovered.length && <Empty>{d.metrics.requirements_counted ? "모든 대상 요구사항에 테스트 케이스가 있습니다." : "승인된 요구사항이 아직 없습니다."}</Empty>}
              </Panel>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
