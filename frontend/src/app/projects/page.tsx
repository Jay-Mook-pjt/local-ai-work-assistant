"use client";

// PHASE 5: project list on the design-system DataTable (sort, column choice, row → project). Same API and filters
// as before (GET /api/projects?q=&status=), same create / edit / archive-or-delete dialogs.

import { Archive, MoreHorizontal, Pencil, Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState } from "react";
import { ProjectFormDialog, ProjectStatusBadge, RemoveProjectDialog } from "@/components/project/ProjectDialogs";
import {
  Button,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  IconButton,
  NativeSelect,
  PageHeader,
  SearchBar,
  cn,
  notify,
  type ColumnDef,
} from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { PROJECT_STATUS_LABEL } from "@/lib/project";
import { listProjects } from "@/services/projects";
import { PROJECT_STATUSES, type Project, type ProjectFilters } from "@/types/project";

type StatusFilter = NonNullable<ProjectFilters["status"]>;

export default function ProjectsPage() {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<StatusFilter>("ACTIVE");
  const deferredQ = useDeferredValue(q);
  const { data, error, loading, reload } = useAsync(() => listProjects({ q: deferredQ, status }), [deferredQ, status]);
  const [editing, setEditing] = useState<Project | "new" | null>(null);
  const [removing, setRemoving] = useState<Project | null>(null);
  const filtered = !!q || status !== "ACTIVE";

  const columns: ColumnDef<Project, unknown>[] = [
    {
      id: "name",
      header: "프로젝트",
      accessorFn: (p) => p.name,
      cell: (c) => {
        const p = c.row.original;
        return (
          <div className="min-w-0 py-1.5">
            <p className="flex items-center gap-2">
              <span className="truncate font-medium">{p.name}</span>
              <span className="shrink-0 font-mono text-caption text-muted-foreground">{p.project_code}</span>
            </p>
            {p.description && <p className="line-clamp-1 text-caption text-muted-foreground">{p.description}</p>}
          </div>
        );
      },
    },
    { id: "customer", header: "고객사", accessorFn: (p) => p.customer_name || "", meta: { hideable: true }, cell: (c) => (c.getValue() as string) || <span className="text-muted-foreground">–</span> },
    { id: "status", header: "상태", accessorFn: (p) => p.status, cell: (c) => <ProjectStatusBadge status={c.row.original.status} /> },
    { id: "meetings", header: "회의록", accessorFn: (p) => p.meeting_count, meta: { numeric: true } },
    {
      id: "open",
      header: "미완료 업무",
      accessorFn: (p) => p.open_action_count,
      meta: { numeric: true },
      cell: (c) => <span className={cn(c.row.original.open_action_count > 0 && "font-semibold text-warning-text")}>{c.row.original.open_action_count}</span>,
    },
    {
      id: "last",
      header: "최근 회의",
      accessorFn: (p) => p.last_meeting_date ?? "",
      meta: { numeric: true },
      cell: (c) => (c.row.original.last_meeting_date ? formatDate(c.row.original.last_meeting_date) : <span className="text-muted-foreground">–</span>),
    },
    {
      id: "period",
      header: "기간",
      accessorFn: (p) => p.end_date ?? "",
      meta: { hideable: true, defaultHidden: true },
      cell: (c) => {
        const p = c.row.original;
        return p.start_date || p.end_date ? (
          <span className="tabular whitespace-nowrap">
            {p.start_date ? formatDate(p.start_date) : "?"} – {p.end_date ? formatDate(p.end_date) : "?"}
          </span>
        ) : (
          <span className="text-muted-foreground">–</span>
        );
      },
    },
    {
      id: "actions",
      header: "",
      enableSorting: false,
      enableHiding: false,
      meta: { width: "48px", align: "right" },
      cell: (c) => {
        const p = c.row.original;
        return (
          <div onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <IconButton label={`${p.name} 메뉴`} size="icon-sm">
                  <MoreHorizontal />
                </IconButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem onSelect={() => setEditing(p)}>
                  <Pencil />
                  수정
                </DropdownMenuItem>
                <DropdownMenuItem danger onSelect={() => setRemoving(p)}>
                  <Archive />
                  보관 · 삭제
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <PageHeader
        title="프로젝트"
        description="프로젝트별로 회의 이력·결정사항·후속 업무를 모아 봅니다."
        actions={
          <Button variant="primary" onClick={() => setEditing("new")}>
            <Plus />새 프로젝트
          </Button>
        }
      />

      <DataTable
        columns={columns}
        data={data ?? []}
        getRowId={(p) => p.id}
        onRowClick={(p) => router.push(`/projects/${p.id}`)}
        loading={loading && !data}
        error={error?.message}
        onRetry={reload}
        caption="프로젝트 목록"
        toolbar={
          <>
            <SearchBar value={q} onValueChange={setQ} slashShortcut placeholder="프로젝트명, 코드, 고객사, 담당자, 키워드" aria-label="프로젝트 검색" />
            <NativeSelect className="w-auto" value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)} aria-label="상태">
              <option value="ACTIVE">보관 제외</option>
              <option value="ALL">전체 (보관 포함)</option>
              {PROJECT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {PROJECT_STATUS_LABEL[s]}
                </option>
              ))}
            </NativeSelect>
            {data && <span className="tabular text-small text-muted-foreground">{data.length}개</span>}
          </>
        }
        empty={
          filtered
            ? { title: "조건에 맞는 프로젝트가 없습니다", description: "검색어나 상태를 바꿔 보세요." }
            : {
                title: "아직 프로젝트가 없습니다",
                description: "프로젝트를 만들고 회의를 연결하면 이전 회의의 결정사항과 미완료 업무를 이어서 볼 수 있습니다.",
                action: (
                  <Button variant="primary" size="sm" onClick={() => setEditing("new")}>
                    <Plus />첫 프로젝트 만들기
                  </Button>
                ),
              }
        }
      />

      <ProjectFormDialog
        open={editing !== null}
        project={editing && editing !== "new" ? editing : undefined}
        onClose={() => setEditing(null)}
        onSaved={(p) => {
          notify.success(editing === "new" ? `프로젝트 "${p.name}"을(를) 만들었습니다.` : `프로젝트 "${p.name}"을(를) 저장했습니다.`);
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
            notify.success(kind === "archived" ? `"${removing.name}"을(를) 보관했습니다.` : `"${removing.name}"을(를) 삭제했습니다.`, kind === "archived" ? undefined : "연결된 회의록은 그대로 남아 있습니다.");
            setRemoving(null);
            reload();
          }}
        />
      )}
    </>
  );
}
