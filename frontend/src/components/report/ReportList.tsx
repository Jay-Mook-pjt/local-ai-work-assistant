"use client";

import Link from "next/link";
import { Badge, EmptyState } from "@/components/common/ui";
import { formatDateTime } from "@/lib/format";
import type { Report } from "@/types/report";

export function ReportStatus({ r }: { r: Pick<Report, "status" | "generation" | "current_version"> }) {
  if (r.generation === "PENDING") return <Badge className="bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">초안 작성 중</Badge>;
  if (r.generation === "FAILED" && !r.current_version) return <Badge className="bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300">작성 실패</Badge>;
  if (r.status === "FINAL") return <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">확정</Badge>;
  return <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">초안 · 검토 필요</Badge>;
}

export function ReportList({ reports, showProject = true }: { reports: Report[]; showProject?: boolean }) {
  if (!reports.length) return <EmptyState icon="file" title="보고서가 없습니다." description="‘새 보고서’로 기록을 바탕으로 한 초안을 만들 수 있습니다." />;
  return (
    <ul className="divide-y divide-slate-200 dark:divide-slate-800">
      {reports.map((r) => (
        <li key={r.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <Link href={`/reports/${r.id}`} className="text-sm font-medium break-words hover:text-indigo-600 dark:hover:text-indigo-400">
              {r.title}
            </Link>
            <p className="muted mt-0.5 text-xs">
              {r.kind_label}
              {showProject && ` · ${r.project_name ?? (r.project_ids?.length ? `프로젝트 ${r.project_ids.length}개` : "전체 프로젝트")}`}
              {r.assignee && ` · 담당 ${r.assignee}`}
              {r.current_version > 0 && ` · v${r.current_version}`} · 수정 {formatDateTime(r.updated_at)}
            </p>
          </div>
          <ReportStatus r={r} />
        </li>
      ))}
    </ul>
  );
}
