"use client";

import { useAsync } from "@/hooks/useAsync";
import { listProjects } from "@/services/projects";

/** "" = all projects, "none" = without a project, otherwise a project id (archived ones included). */
export function ProjectFilter({ value, onChange, className = "field md:w-48" }: { value: string; onChange: (v: string) => void; className?: string }) {
  const { data } = useAsync(() => listProjects({ status: "ALL" }), []);
  return (
    <select className={className} value={value} onChange={(e) => onChange(e.target.value)} aria-label="프로젝트">
      <option value="">전체 프로젝트</option>
      <option value="none">프로젝트 없음</option>
      {data?.map((p) => (
        <option key={p.id} value={p.id}>
          {p.project_code} · {p.name}
        </option>
      ))}
    </select>
  );
}
