"use client";

// Role-based workspace PHASE 4 — My Schedule (decision D5: dates only, no outside calendar). The next 14 days of my work
// (due dates), milestones, project end dates and meetings on file. GET /api/workspace/my-schedule.

import { useCurrentProject } from "@/components/layout/ProjectContext";
import { Badge, PageHeader, Panel, type Tone } from "@/components/ui";
import { DashboardError, DashboardLoading, Due, Empty, Row } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { KIND_LABEL } from "@/lib/workspaceView";
import { getMySchedule } from "@/services/workspace";
import type { ScheduleEntry } from "@/types/workspace";

const LABEL: Record<ScheduleEntry["kind"], string> = { ...KIND_LABEL, MILESTONE: "마일스톤", PROJECT_END: "프로젝트 종료", MEETING: "회의" };
const TONE: Partial<Record<ScheduleEntry["kind"], Tone>> = { MILESTONE: "primary", PROJECT_END: "warning", MEETING: "info" };
const WEEKDAY = ["일", "월", "화", "수", "목", "금", "토"];

function Entry({ e, today }: { e: ScheduleEntry; today: string }) {
  return (
    <Row href={e.href}>
      <Badge tone={TONE[e.kind] ?? "outline"} className="w-24 shrink-0 justify-center">
        {LABEL[e.kind]}
      </Badge>
      <div className="min-w-0 flex-1">
        <p className="truncate">{e.title}</p>
        <p className="text-caption text-muted-foreground">
          <span className="font-mono">{e.project_code}</span>
          {e.status_label ? ` · ${e.status_label}` : ""}
        </p>
      </div>
      {e.overdue && (
        <span className="w-16 shrink-0 text-right">
          <Due due={e.date} today={today} />
        </span>
      )}
    </Row>
  );
}

export default function MySchedulePage() {
  const { current } = useCurrentProject();
  const data = useAsync(() => getMySchedule(current?.id), [current?.id]);
  const d = data.data;
  const days = d ? [...new Set(d.entries.map((e) => e.date))] : [];

  return (
    <>
      <PageHeader
        title="내 일정"
        description={`${d ? `${formatDate(d.today)} – ${formatDate(d.end)} · ` : ""}내 업무 마감 · 마일스톤 · 프로젝트 종료 · 회의 날짜 (외부 캘린더와 연결하지 않습니다)`}
      />
      {data.error && !d ? (
        <DashboardError message={data.error.message} onRetry={data.reload} />
      ) : !d ? (
        <DashboardLoading />
      ) : (
        <div className="space-y-6">
          {d.overdue.length > 0 && (
            <Panel title="마감 지남" meta={<span className="text-small text-danger-text">{d.overdue.length}건</span>} bodyClassName="divide-y divide-border p-0">
              {d.overdue.map((e) => (
                <Entry key={`o-${e.kind}-${e.title}`} e={e} today={d.today} />
              ))}
            </Panel>
          )}
          {days.map((day) => {
            const dt = new Date(`${day}T00:00:00`);
            return (
              <Panel
                key={day}
                title={`${formatDate(day)} (${WEEKDAY[dt.getDay()]})`}
                meta={day === d.today ? <Badge tone="primary">오늘</Badge> : undefined}
                bodyClassName="divide-y divide-border p-0"
              >
                {d.entries
                  .filter((e) => e.date === day)
                  .map((e) => (
                    <Entry key={`${e.kind}-${e.title}-${e.href}`} e={e} today={d.today} />
                  ))}
              </Panel>
            );
          })}
          {!days.length && !d.overdue.length && (
            <Panel>
              <Empty>앞으로 14일 동안 잡힌 일정이 없습니다.</Empty>
            </Panel>
          )}
        </div>
      )}
    </>
  );
}
