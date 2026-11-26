"use client";

import { useDeferredValue, useState } from "react";
import { Alert, Badge, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { SourceChip } from "@/components/meeting/SourceChip";
import { RecordFilterBar } from "@/components/project/RecordFilters";
import { useAsync } from "@/hooks/useAsync";
import { listIssues, type RecordFilters } from "@/services/tasks";

const KIND: Record<string, [string, string]> = {
  CONFIRMED: ["확정 이슈", "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300"],
  OPEN_ISSUE: ["회의록 미결 사항", "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"],
  NEXT_CHECK: ["다음 회의 확인", "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"],
};
const STATUS: Record<string, string> = { OPEN: "미해결", IN_PROGRESS: "진행 중", RESOLVED: "해결", ON_HOLD: "보류", UNKNOWN: "확인 필요" };

export default function IssuesPage() {
  const [f, setF] = useState<RecordFilters>({ kind: "ALL" });
  const q = useDeferredValue(f.q ?? "");
  const { data, error, loading } = useAsync(() => listIssues({ ...f, q }), [JSON.stringify({ ...f, q })]);
  return (
    <>
      <PageHeader title="이슈" description="확정된 프로젝트 이슈와 회의록의 미결 사항·다음 회의 확인 사항을 모아 봅니다." />
      <Card>
        <RecordFilterBar
          f={f}
          set={(p) => setF((o) => ({ ...o, ...p }))}
          kinds={[["ALL", "전체"], ["CONFIRMED", "확정 이슈"], ["OPEN_ISSUE", "회의록 미결 사항"], ["NEXT_CHECK", "다음 회의 확인"]]}
          statuses={Object.entries(STATUS)}
        />
        {error && <Alert title="이슈를 불러오지 못했습니다.">{error.message}</Alert>}
        {loading && !data && <Loading />}
        {data &&
          (data.length ? (
            <ul className="space-y-2">
              {data.map((i) => {
                const [label, tone] = KIND[i.kind];
                return (
                  <li key={i.id} className="rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-800">
                    <div className="mb-1 flex flex-wrap items-center gap-2">
                      <Badge className={tone}>{label}</Badge>
                      {i.kind === "CONFIRMED" && <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{STATUS[i.status] ?? i.status}</Badge>}
                      {i.project && <span className="muted font-mono text-xs">{i.project.project_code}</span>}
                      {i.meeting_id && i.meeting_title && i.meeting_date && <SourceChip s={{ meeting_id: i.meeting_id, meeting_title: i.meeting_title, meeting_date: i.meeting_date }} />}
                    </div>
                    <p>{i.content}</p>
                  </li>
                );
              })}
            </ul>
          ) : (
            <EmptyState icon="alert" title="조건에 맞는 이슈가 없습니다." />
          ))}
      </Card>
    </>
  );
}
