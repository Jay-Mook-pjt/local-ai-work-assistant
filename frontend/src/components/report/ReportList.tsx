"use client";

import Link from "next/link";
import { Badge, EmptyState } from "@/components/common/ui";
import { formatDateTime } from "@/lib/format";
import { isPersonal, type Report } from "@/types/report";

export function ReportStatus({ r }: { r: Pick<Report, "status" | "generation" | "current_version" | "kind"> }) {
  if (r.generation === "PENDING") return <Badge className="bg-primary-subtle text-primary">초안 작성 중</Badge>;
  if (r.generation === "FAILED" && !r.current_version) return <Badge className="bg-danger-subtle text-danger-text">작성 실패</Badge>;
  if (r.status === "FINAL") return <Badge className="bg-success-subtle text-success-text">{isPersonal(r.kind) ? "제출됨" : "확정"}</Badge>;
  return <Badge className="bg-surface-muted text-foreground-secondary">초안 · 검토 필요</Badge>;
}

export function ReportList({ reports, showProject = true, emptyText = "‘새 보고서’로 기록을 바탕으로 한 초안을 만들 수 있습니다." }: { reports: Report[]; showProject?: boolean; emptyText?: string }) {
  if (!reports.length) return <EmptyState icon="file" title="보고서가 없습니다." description={emptyText} />;
  return (
    <ul className="divide-y divide-border">
      {reports.map((r) => (
        <li key={r.id} className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <Link href={`/reports/${r.id}`} className="text-sm font-medium break-words hover:text-primary">
              {r.title}
            </Link>
            <p className="muted mt-0.5 text-xs">
              {r.kind_label}
              {showProject && ` · ${r.project_name ?? (r.project_ids?.length ? `프로젝트 ${r.project_ids.length}개` : "전체 프로젝트")}`}
              {r.owner_name ? ` · 작성 ${r.owner_name}` : r.assignee && ` · 담당 ${r.assignee}`}
              {r.current_version > 0 && ` · v${r.current_version}`} · 수정 {formatDateTime(r.updated_at)}
            </p>
          </div>
          <ReportStatus r={r} />
        </li>
      ))}
    </ul>
  );
}
