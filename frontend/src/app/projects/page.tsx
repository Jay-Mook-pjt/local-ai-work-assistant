"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { Icon } from "@/components/common/Icon";
import { Alert, Button, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { ProjectFormDialog, ProjectStatusBadge, RemoveProjectDialog } from "@/components/project/ProjectDialogs";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { PROJECT_STATUS_LABEL } from "@/lib/project";
import { listProjects } from "@/services/projects";
import { PROJECT_STATUSES, type Project, type ProjectFilters } from "@/types/project";

type StatusFilter = NonNullable<ProjectFilters["status"]>;

export default function ProjectsPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<StatusFilter>("ACTIVE");
  const deferredQ = useDeferredValue(q);
  const { data, error, loading, reload } = useAsync(() => listProjects({ q: deferredQ, status }), [deferredQ, status]);
  const [editing, setEditing] = useState<Project | "new" | null>(null);
  const [removing, setRemoving] = useState<Project | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const filtered = !!q || status !== "ACTIVE";

  return (
    <>
      <PageHeader
        title="프로젝트"
        description="프로젝트별로 회의 이력·결정사항·후속 업무를 모아 봅니다."
        actions={
          <Button icon="plus" onClick={() => setEditing("new")}>
            새 프로젝트
          </Button>
        }
      />
      {notice && (
        <div className="mb-4">
          <Alert tone="success">{notice}</Alert>
        </div>
      )}
      <Card>
        <div className="mb-4 grid gap-3 md:grid-cols-[1fr_auto]">
          <div className="relative">
            <Icon name="search" className="absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input className="field pl-9" placeholder="프로젝트명, 코드, 고객사, 담당자, 키워드 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="프로젝트 검색" />
          </div>
          <select className="field md:w-40" value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)} aria-label="상태">
            <option value="ACTIVE">보관 제외</option>
            <option value="ALL">전체 (보관 포함)</option>
            {PROJECT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {PROJECT_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {error && <Alert title="목록을 불러오지 못했습니다.">{error.message}</Alert>}
        {loading && !data && <Loading />}
        {data &&
          (data.length ? (
            <div className="-mx-5 overflow-x-auto">
              <table className="w-full min-w-[44rem] text-sm">
                <thead className="muted text-left text-xs">
                  <tr className="border-b border-slate-200 dark:border-slate-800">
                    <th className="px-5 py-2 font-medium">프로젝트</th>
                    <th className="px-3 py-2 text-right font-medium">회의록</th>
                    <th className="px-3 py-2 text-right font-medium">미완료 업무</th>
                    <th className="px-3 py-2 font-medium">최근 회의</th>
                    <th className="px-3 py-2 font-medium">상태</th>
                    <th className="px-5 py-2" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {data.map((p) => (
                    <tr key={p.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                      <td className="max-w-md px-5 py-3">
                        <Link href={`/projects/${p.id}`} className="font-medium hover:text-indigo-600 dark:hover:text-indigo-400">
                          {p.name}
                        </Link>
                        <span className="muted ml-2 font-mono text-xs">{p.project_code}</span>
                        {p.description && <p className="muted mt-0.5 line-clamp-1 text-xs">{p.description}</p>}
                      </td>
                      <td className="px-3 py-3 text-right tabular-nums">{p.meeting_count}</td>
                      <td className="px-3 py-3 text-right tabular-nums">
                        <span className={p.open_action_count ? "font-semibold text-amber-700 dark:text-amber-400" : ""}>{p.open_action_count}</span>
                      </td>
                      <td className="px-3 py-3 whitespace-nowrap">{p.last_meeting_date ? formatDate(p.last_meeting_date) : <span className="muted">-</span>}</td>
                      <td className="px-3 py-3">
                        <ProjectStatusBadge status={p.status} />
                      </td>
                      <td className="px-5 py-3 text-right whitespace-nowrap">
                        <Button variant="ghost" className="px-2" aria-label={`${p.name} 수정`} onClick={() => setEditing(p)}>
                          <Icon name="edit" />
                        </Button>
                        <Button variant="ghost" className="px-2" aria-label={`${p.name} 보관 또는 삭제`} onClick={() => setRemoving(p)}>
                          <Icon name="trash" />
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : filtered ? (
            <EmptyState icon="search" title="조건에 맞는 프로젝트가 없습니다." />
          ) : (
            <EmptyState
              icon="folder"
              title="아직 프로젝트가 없습니다."
              description="프로젝트를 만들고 회의를 연결하면 이전 회의의 결정사항과 미완료 업무를 이어서 볼 수 있습니다."
              action={
                <Button icon="plus" onClick={() => setEditing("new")}>
                  첫 프로젝트 만들기
                </Button>
              }
            />
          ))}
      </Card>

      <ProjectFormDialog
        open={editing !== null}
        project={editing && editing !== "new" ? editing : undefined}
        onClose={() => setEditing(null)}
        onSaved={(p) => {
          setNotice(editing === "new" ? `프로젝트 "${p.name}"을(를) 만들었습니다.` : `프로젝트 "${p.name}"을(를) 저장했습니다.`);
          setEditing(null);
          reload();
        }}
      />
      {removing && (
        <RemoveProjectDialog
          open
          project={removing}
          onClose={() => setRemoving(null)}
          onDone={(kind) => {
            setNotice(kind === "archived" ? `"${removing.name}"을(를) 보관했습니다.` : `"${removing.name}"을(를) 삭제했습니다. 연결된 회의록은 그대로 남아 있습니다.`);
            setRemoving(null);
            reload();
          }}
        />
      )}
    </>
  );
}
