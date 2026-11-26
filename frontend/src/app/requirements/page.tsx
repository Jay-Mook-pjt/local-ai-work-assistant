"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { RequirementDialog, RequirementTable } from "@/components/si/Requirements";
import { useAsync } from "@/hooks/useAsync";
import { CATEGORIES, CATEGORY_LABEL, REQ_STATUSES, REQ_STATUS_LABEL } from "@/lib/req";
import { listProjects } from "@/services/projects";
import { listRequirements } from "@/services/req";
import { listMembers } from "@/services/si";
import type { ReqStatus, Requirement } from "@/types/req";

function Open({ r, onClose, onSaved }: { r: Requirement; onClose: () => void; onSaved: () => void }) {
  const members = useAsync(() => listMembers(r.project_id), [r.project_id]);
  if (!members.data) return null;
  return <RequirementDialog projectId={r.project_id} id={r.id} members={members.data} canCreate={false} onClose={onClose} onSaved={onSaved} />;
}

export default function RequirementsPage() {
  const [status, setStatus] = useState<ReqStatus | "">("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const list = useAsync(() => listRequirements(null, { status, category, q }), [status, category, q]);
  const projects = useAsync(() => listProjects({ status: "ALL" }), []);
  const [open, setOpen] = useState<Requirement | null>(null);
  const name = (pid: string) => {
    const p = projects.data?.find((x) => x.id === pid);
    return (
      <Link href={`/projects/${pid}?tab=requirements`} className="hover:text-indigo-600">
        {p ? p.project_code : "…"}
      </Link>
    );
  };
  return (
    <>
      <PageHeader title="요구사항" description="볼 수 있는 모든 프로젝트의 요구사항입니다. 등록은 프로젝트 상세의 ‘요구사항’ 탭에서 합니다." />
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as ReqStatus | "")}>
            <option value="">모든 상태</option>
            {REQ_STATUSES.map((s) => (
              <option key={s} value={s}>
                {REQ_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <select className="field w-32 py-1.5 text-sm" aria-label="분류" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">모든 분류</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABEL[c]}
              </option>
            ))}
          </select>
          <input className="field max-w-xs py-1.5 text-sm" placeholder="ID·제목·설명 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="검색" />
        </div>
        {list.error && <Alert>{list.error.message}</Alert>}
        {list.loading && !list.data && <Loading />}
        {list.data && list.data.length === 0 && <EmptyState icon="file" title="요구사항이 없습니다" />}
        {list.data && list.data.length > 0 && <RequirementTable rows={list.data} projectName={name} onOpen={(id) => setOpen(list.data!.find((r) => r.id === id) ?? null)} />}
      </Card>
      {open && <Open r={open} onClose={() => setOpen(null)} onSaved={list.reload} />}
    </>
  );
}
