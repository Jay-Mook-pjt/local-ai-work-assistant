"use client";

// Role-based workspace PHASE 8 — my work reports. A daily or weekly draft from MY records only (achievements = what I did in
// the period, as the app recorded it), then edited, versioned, submitted and exported like any report (/reports/{id}).
// Before submission only I can see it; after, the PM / PL of its project can read it and quote it.

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { ReportList } from "@/components/report/ReportList";
import { Button, Callout, FormField, Input, PageHeader, Panel, Spinner, Tabs } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { periodOf } from "@/lib/myReports";
import { createMyReport, listMyReports } from "@/services/reports";
import type { PersonalKind } from "@/types/report";

export default function MyReportsPage() {
  const router = useRouter();
  const { current } = useCurrentProject();
  const list = useAsync(() => listMyReports(), [], { pollMs: 2000, shouldPoll: (d) => !!d?.some((r) => r.generation === "PENDING") });
  const [kind, setKind] = useState<PersonalKind>("DAILY_PERSONAL");
  const [day, setDay] = useState(""); // "" = today (decided by the server; no clock read while rendering)
  const [project, setProject] = useState<string | null>(null); // null = follow the sidebar's project
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pid = project ?? current?.id ?? "";
  const period = day ? periodOf(kind, day) : null;

  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await createMyReport({ kind, project_id: pid || null, ...(period ?? {}) });
      router.push(`/reports/${r.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="내 업무보고" description="내 기록(WBS · 결함 · 테스트 수행 · 회의 업무 · 업무 기록)으로 일일 · 주간 업무보고 초안을 만듭니다. 제출 전에는 나만 볼 수 있습니다." />
      <div className="grid items-start gap-5 lg:grid-cols-[22rem_minmax(0,1fr)]">
        <Panel title="새 업무보고" bodyClassName="space-y-3 p-4">
          <Tabs<PersonalKind>
            variant="segmented"
            label="보고 종류"
            value={kind}
            onChange={setKind}
            tabs={[
              { id: "DAILY_PERSONAL", label: "일일" },
              { id: "WEEKLY_PERSONAL", label: "주간" },
            ]}
          />
          <FormField id="mr-day" label={kind === "DAILY_PERSONAL" ? "날짜" : "주 (그 주의 아무 날)"} hint={!period ? (kind === "DAILY_PERSONAL" ? "비워 두면 오늘" : "비워 두면 이번 주") : period.period_start === period.period_end ? period.period_start : `${period.period_start} ~ ${period.period_end}`}>
            <Input id="mr-day" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
          </FormField>
          <FormField id="mr-project" label="프로젝트" hint={pid ? "이 프로젝트의 기록만 씁니다. 제출하면 이 프로젝트 PM · PL이 읽고 보고서에 인용할 수 있습니다." : "내가 참여한 모든 프로젝트의 기록을 씁니다(여러 프로젝트 보고서는 PM 보고서에 인용되지 않습니다)."}>
            <ProjectSelect id="mr-project" value={pid} onChange={setProject} emptyLabel="참여한 모든 프로젝트" />
          </FormField>
          {error && <Callout tone="danger">{error}</Callout>}
          <Button variant="primary" className="w-full" loading={busy} onClick={() => void create()}>
            초안 만들기
          </Button>
          <p className="text-caption text-muted-foreground">이 Mac의 로컬 AI가 초안을 씁니다. 실적 칸은 내 기록만 근거로 하고, 근거가 없는 줄은 ‘근거 없음’으로 표시합니다.</p>
        </Panel>
        <Panel title="내 업무보고" bodyClassName="px-4">
          {list.error ? (
            <Callout tone="danger" className="my-4">
              {list.error.message}
            </Callout>
          ) : !list.data ? (
            <Spinner className="my-4 size-4" />
          ) : (
            <ReportList reports={list.data} emptyText="왼쪽에서 날짜와 프로젝트를 고르고 ‘초안 만들기’를 누르세요." />
          )}
        </Panel>
      </div>
    </>
  );
}
