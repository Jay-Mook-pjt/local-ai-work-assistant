"use client";

import { Icon } from "@/components/common/Icon";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import type { RecordFilters } from "@/services/tasks";

/** Keyword · project · period · kind (+ optional status) filters for decisions / issues. */
export function RecordFilterBar({
  f,
  set,
  kinds,
  statuses,
}: {
  f: RecordFilters;
  set: (patch: Partial<RecordFilters>) => void;
  kinds: [string, string][];
  statuses?: [string, string][];
}) {
  return (
    <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-[1fr_auto_auto_auto_auto_auto]">
      <div className="relative sm:col-span-2 xl:col-span-1">
        <Icon name="search" className="absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <input className="field pl-9" placeholder="내용 검색" value={f.q ?? ""} onChange={(e) => set({ q: e.target.value })} aria-label="검색어" />
      </div>
      <ProjectFilter value={f.project ?? ""} onChange={(project) => set({ project })} className="field xl:w-44" />
      <select className="field xl:w-36" value={f.kind ?? "ALL"} onChange={(e) => set({ kind: e.target.value, status: "" })} aria-label="종류">
        {kinds.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      {statuses ? (
        <select className="field xl:w-32" value={f.status ?? ""} onChange={(e) => set({ status: e.target.value, kind: e.target.value ? "CONFIRMED" : f.kind })} aria-label="상태">
          <option value="">전체 상태</option>
          {statuses.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      ) : (
        <span className="hidden xl:block" />
      )}
      <input type="date" className="field xl:w-36" value={f.from ?? ""} max={f.to || undefined} onChange={(e) => set({ from: e.target.value })} aria-label="시작일" />
      <input type="date" className="field xl:w-36" value={f.to ?? ""} min={f.from || undefined} onChange={(e) => set({ to: e.target.value })} aria-label="종료일" />
    </div>
  );
}
