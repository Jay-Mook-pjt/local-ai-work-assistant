"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Card, EmptyState, Loading, PageHeader, cx } from "@/components/common/ui";
import { DefectDialog, DefectTable } from "@/components/si/Quality";
import { useAsync } from "@/hooks/useAsync";
import { DEFECT_LABEL, DEFECT_STATUSES, SEVERITIES, SEVERITY_LABEL, rate } from "@/lib/quality";
import { listDefects, listQuality } from "@/services/quality";
import { listMembers } from "@/services/si";
import type { Defect, DefectStatus, Severity } from "@/types/quality";

function Open({ d, onClose, onSaved }: { d: Defect; onClose: () => void; onSaved: () => void }) {
  const members = useAsync(() => listMembers(d.project_id), [d.project_id]);
  if (!members.data) return null;
  return <DefectDialog projectId={d.project_id} id={d.id} members={members.data} canCreate={false} onClose={onClose} onSaved={onSaved} />;
}

export default function QualityPage() {
  const rows = useAsync(() => listQuality(), []);
  const [status, setStatus] = useState<DefectStatus | "">("");
  const [severity, setSeverity] = useState<Severity | "">("");
  const [openOnly, setOpenOnly] = useState(true);
  const defects = useAsync(() => listDefects(null, { status, severity, open_only: openOnly && !status }), [status, severity, openOnly]);
  const [open, setOpen] = useState<Defect | null>(null);
  const code = (pid: string) => {
    const p = rows.data?.find((x) => x.id === pid);
    return (
      <Link href={`/projects/${pid}?tab=quality`} className="hover:text-indigo-600">
        {p ? p.project_code : "…"}
      </Link>
    );
  };
  return (
    <>
      <PageHeader
        title="테스트 · 품질"
        description="볼 수 있는 프로젝트(보관 제외)의 테스트 커버리지와 결함입니다. 테스트 케이스·차수·결과 기록은 프로젝트 상세의 ‘품질’ 탭에서 합니다."
      />
      <div className="space-y-4">
        <Card title="프로젝트별 품질">
          {rows.error && <Alert>{rows.error.message}</Alert>}
          {rows.loading && !rows.data && <Loading />}
          {rows.data && rows.data.length === 0 && <EmptyState icon="check" title="프로젝트가 없습니다" />}
          {rows.data && rows.data.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm">
                <thead>
                  <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
                    <th className="py-1.5 pr-2 font-medium">프로젝트</th>
                    <th className="py-1.5 pr-2 text-right font-medium">대상 요구사항</th>
                    <th className="py-1.5 pr-2 text-right font-medium">테스트 커버리지</th>
                    <th className="py-1.5 pr-2 text-right font-medium">테스트 통과</th>
                    <th className="py-1.5 pr-2 text-right font-medium">테스트 케이스</th>
                    <th className="py-1.5 text-right font-medium">미해결 결함</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.data.map((r) => (
                    <tr key={r.id} className="border-b border-slate-100 dark:border-slate-800">
                      <td className="py-1.5 pr-2">
                        <Link href={`/projects/${r.id}?tab=quality`} className="hover:text-indigo-600">
                          <span className="muted text-xs">{r.project_code}</span> {r.name}
                        </Link>
                      </td>
                      <td className="py-1.5 pr-2 text-right tabular-nums">{r.counted}</td>
                      <td className="py-1.5 pr-2 text-right tabular-nums">{rate(r.coverage)}</td>
                      <td className="py-1.5 pr-2 text-right tabular-nums">{rate(r.pass_rate)}</td>
                      <td className="py-1.5 pr-2 text-right tabular-nums">{r.cases}</td>
                      <td className={cx("py-1.5 text-right tabular-nums", r.critical_open > 0 && "font-medium text-red-700 dark:text-red-400")}>
                        {r.open_defects}
                        {r.critical_open > 0 && ` (치명 ${r.critical_open})`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="muted mt-2 text-xs">커버리지·통과 비율의 대상은 승인 이후 상태(승인·진행 중·구현 완료·검증 완료)의 요구사항입니다.</p>
        </Card>
        <Card title="결함">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <select className="field w-32 py-1.5 text-sm" aria-label="결함 상태" value={status} onChange={(e) => setStatus(e.target.value as DefectStatus | "")}>
              <option value="">모든 상태</option>
              {DEFECT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {DEFECT_LABEL[s]}
                </option>
              ))}
            </select>
            <select className="field w-28 py-1.5 text-sm" aria-label="심각도" value={severity} onChange={(e) => setSeverity(e.target.value as Severity | "")}>
              <option value="">모든 심각도</option>
              {SEVERITIES.map((s) => (
                <option key={s} value={s}>
                  {SEVERITY_LABEL[s]}
                </option>
              ))}
            </select>
            <label className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" checked={openOnly && !status} disabled={!!status} onChange={(e) => setOpenOnly(e.target.checked)} /> 미해결만
            </label>
          </div>
          {defects.error && <Alert>{defects.error.message}</Alert>}
          {defects.loading && !defects.data && <Loading />}
          {defects.data && defects.data.length === 0 && <EmptyState icon="alert" title="결함이 없습니다" />}
          {defects.data && defects.data.length > 0 && <DefectTable rows={defects.data} projectName={code} onOpen={setOpen} />}
        </Card>
      </div>
      {open && <Open d={open} onClose={() => setOpen(null)} onSaved={defects.reload} />}
    </>
  );
}
