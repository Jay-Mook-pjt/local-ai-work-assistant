"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Alert, Button, Card, Loading, PageHeader } from "@/components/common/ui";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import { NewReportDialog } from "@/components/report/NewReportDialog";
import { ReportList } from "@/components/report/ReportList";
import { useAsync } from "@/hooks/useAsync";
import { listReports, reportKinds } from "@/services/reports";

function ReportsView() {
  const router = useRouter();
  const params = useSearchParams();
  const [f, setF] = useState({ project: params.get("project") ?? "", kind: "", status: params.get("status") === "DRAFT" || params.get("status") === "FINAL" ? (params.get("status") as string) : "" });
  const [creating, setCreating] = useState(params.get("new") === "1");
  const { data: kinds } = useAsync(() => reportKinds(), []);
  const { data, error, loading } = useAsync(() => listReports(f), [JSON.stringify(f)], {
    pollMs: 2500,
    shouldPoll: (d) => !!d?.some((r) => r.generation === "PENDING"),
  });
  return (
    <>
      <PageHeader
        title="보고서"
        description="회의록·업무·결정·이슈·문서 기록으로 보고서 초안을 만들고, 수정 이력과 함께 DOCX·PDF로 내보냅니다."
        actions={
          <>
            <Link href="/reports/templates" className="text-sm text-indigo-600 hover:underline dark:text-indigo-400">
              템플릿 관리
            </Link>
            <Button icon="plus" onClick={() => setCreating(true)}>
              새 보고서
            </Button>
          </>
        }
      />
      <Card>
        <div className="mb-3 flex flex-col gap-2 md:flex-row">
          <ProjectFilter value={f.project} onChange={(project) => setF((o) => ({ ...o, project }))} />
          <select className="field md:w-48" value={f.kind} onChange={(e) => setF((o) => ({ ...o, kind: e.target.value }))} aria-label="종류">
            <option value="">모든 종류</option>
            {kinds?.map((k) => (
              <option key={k.kind} value={k.kind}>
                {k.label}
              </option>
            ))}
          </select>
          <select className="field md:w-36" value={f.status} onChange={(e) => setF((o) => ({ ...o, status: e.target.value }))} aria-label="상태">
            <option value="">모든 상태</option>
            <option value="DRAFT">초안</option>
            <option value="FINAL">확정</option>
          </select>
        </div>
        {error && <Alert title="보고서를 불러오지 못했습니다.">{error.message}</Alert>}
        {loading && !data && <Loading />}
        {data && <ReportList reports={data} />}
      </Card>
      <NewReportDialog
        open={creating}
        projectId={params.get("project") && params.get("new") === "1" ? (params.get("project") ?? undefined) : undefined}
        onClose={() => setCreating(false)}
        onCreated={(r) => (setCreating(false), router.push(`/reports/${r.id}`))}
      />
    </>
  );
}

export default function ReportsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ReportsView />
    </Suspense>
  );
}
