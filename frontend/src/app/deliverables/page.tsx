"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { DelivDialog, DelivTable } from "@/components/si/Deliverables";
import { useAsync } from "@/hooks/useAsync";
import { DELIV_STATUSES, DELIV_STATUS_LABEL } from "@/lib/deliv";
import { todayIso } from "@/lib/format";
import { listDelivTypes, listDeliverables } from "@/services/deliv";
import { listProjects } from "@/services/projects";
import { listMembers, listPhases } from "@/services/si";
import type { DelivStatus, Deliverable } from "@/types/deliv";

function Open({ d, onClose, onSaved }: { d: Deliverable; onClose: () => void; onSaved: () => void }) {
  const ctx = useAsync(() => Promise.all([listDelivTypes(d.project_id), listMembers(d.project_id), listPhases(d.project_id)]), [d.project_id]);
  if (!ctx.data) return null;
  const [types, members, phases] = ctx.data;
  return <DelivDialog projectId={d.project_id} id={d.id} types={types} members={members} phases={phases.phases} canCreate={false} onClose={onClose} onSaved={onSaved} />;
}

export default function DeliverablesPage() {
  const [status, setStatus] = useState<DelivStatus | "">("");
  const [q, setQ] = useState("");
  const list = useAsync(() => listDeliverables(null, { status, q }), [status, q]);
  const projects = useAsync(() => listProjects({ status: "ALL" }), []);
  const [open, setOpen] = useState<Deliverable | null>(null);
  const name = (pid: string) => {
    const p = projects.data?.find((x) => x.id === pid);
    return (
      <Link href={`/projects/${pid}?tab=deliverables`} className="hover:text-indigo-600">
        {p ? p.project_code : "…"}
      </Link>
    );
  };
  const overdue = list.data?.filter((d) => d.overdue).length ?? 0;
  return (
    <>
      <PageHeader title="산출물" description="볼 수 있는 모든 프로젝트의 산출물입니다. 등록·누락 확인은 프로젝트 상세의 ‘산출물’ 탭에서 합니다." />
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as DelivStatus | "")}>
            <option value="">모든 상태</option>
            {DELIV_STATUSES.map((s) => (
              <option key={s} value={s}>
                {DELIV_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <input className="field max-w-xs py-1.5 text-sm" placeholder="산출물 이름 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="검색" />
          {overdue > 0 && <span className="text-sm text-red-700 dark:text-red-400">제출 예정일 지남 {overdue}건</span>}
        </div>
        {list.error && <Alert>{list.error.message}</Alert>}
        {list.loading && !list.data && <Loading />}
        {list.data && list.data.length === 0 && <EmptyState icon="file" title="산출물이 없습니다" />}
        {list.data && list.data.length > 0 && <DelivTable rows={list.data} today={todayIso()} projectName={name} onOpen={setOpen} />}
      </Card>
      {open && <Open d={open} onClose={() => setOpen(null)} onSaved={list.reload} />}
    </>
  );
}
