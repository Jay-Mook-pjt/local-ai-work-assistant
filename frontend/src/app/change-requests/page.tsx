"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { CrDialog, CrTable } from "@/components/si/ChangeRequests";
import { useAsync } from "@/hooks/useAsync";
import { CR_STATUSES, CR_STATUS_LABEL } from "@/lib/req";
import { listProjects } from "@/services/projects";
import { listChangeRequests } from "@/services/req";
import type { ChangeRequest, CrStatus } from "@/types/req";

export default function ChangeRequestsPage() {
  const [status, setStatus] = useState<CrStatus | "">("");
  const [q, setQ] = useState("");
  const list = useAsync(() => listChangeRequests(null, { status, q }), [status, q]);
  const projects = useAsync(() => listProjects({ status: "ALL" }), []);
  const [open, setOpen] = useState<ChangeRequest | null>(null);
  const name = (pid: string) => {
    const p = projects.data?.find((x) => x.id === pid);
    return (
      <Link href={`/projects/${pid}?tab=changes`} className="hover:text-indigo-600">
        {p ? p.project_code : "…"}
      </Link>
    );
  };
  return (
    <>
      <PageHeader title="변경 요청" description="볼 수 있는 모든 프로젝트의 변경 요청입니다. 등록은 프로젝트 상세의 ‘변경 요청’ 탭에서 합니다." />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as CrStatus | "")}>
            <option value="">모든 상태</option>
            {CR_STATUSES.map((s) => (
              <option key={s} value={s}>
                {CR_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <input className="field max-w-xs py-1.5 text-sm" placeholder="ID·제목·내용 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="검색" />
        </div>
        {list.error && <Alert>{list.error.message}</Alert>}
        {list.loading && !list.data && <Loading />}
        {list.data && list.data.length === 0 && <EmptyState icon="refresh" title="변경 요청이 없습니다" />}
        {list.data && list.data.length > 0 && <CrTable rows={list.data} projectName={name} onOpen={(id) => setOpen(list.data!.find((c) => c.id === id) ?? null)} />}
      </Card>
      {open && <CrDialog projectId={open.project_id} id={open.id} canCreate={false} onClose={() => setOpen(null)} onSaved={list.reload} />}
    </>
  );
}
