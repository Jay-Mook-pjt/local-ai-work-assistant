"use client";

// PHASE 6: meeting list on the design-system DataTable. Same API and filters as before (q, from, to, status,
// project); ?project=<id> (sidebar project switcher) presets the project filter. Polls while a meeting is processing.

import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useDeferredValue, useState } from "react";
import { JobStatusBadge, Loading } from "@/components/common/ui";
import { Badge, Button, DataTable, Input, NativeSelect, PageHeader, SearchBar, type ColumnDef } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { JOB_STATUS_LABEL, formatDate, formatDuration, isProcessing } from "@/lib/format";
import { listMeetings } from "@/services/meetings";
import { listProjects } from "@/services/projects";
import { JOB_STATUSES, type JobStatus, type Meeting } from "@/types/meeting";

const columns: ColumnDef<Meeting, unknown>[] = [
  { id: "date", header: "날짜", accessorFn: (m) => m.meeting_date, meta: { width: "104px", numeric: true }, cell: (c) => formatDate(c.row.original.meeting_date) },
  {
    id: "title",
    header: "회의",
    accessorFn: (m) => m.title,
    meta: { mobileTitle: true },
    cell: (c) => {
      const m = c.row.original;
      return (
        <div className="min-w-0 py-1.5">
          <p className="truncate font-medium">{m.title}</p>
          {m.attendees.length > 0 && <p className="truncate text-caption text-muted-foreground">{m.attendees.join(", ")}</p>}
        </div>
      );
    },
  },
  {
    id: "project",
    header: "프로젝트",
    accessorFn: (m) => m.project?.project_code ?? "",
    meta: { hideable: true },
    cell: (c) =>
      c.row.original.project ? (
        <Badge tone="outline" title={c.row.original.project.name} className="font-mono">
          {c.row.original.project.project_code}
        </Badge>
      ) : (
        <span className="text-muted-foreground">–</span>
      ),
  },
  {
    id: "duration",
    header: "길이",
    accessorFn: (m) => m.audio?.duration_seconds ?? 0,
    meta: { numeric: true, hideable: true },
    cell: (c) => (c.row.original.audio ? formatDuration(c.row.original.audio.duration_seconds) : <span className="text-muted-foreground">–</span>),
  },
  { id: "status", header: "상태", accessorFn: (m) => m.status, meta: { width: "112px" }, cell: (c) => <JobStatusBadge status={c.row.original.status} /> },
];

function MeetingsView() {
  const router = useRouter();
  const params = useSearchParams();
  const initialProject = params.get("project");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [status, setStatus] = useState<JobStatus | "ALL">("ALL");
  const [project, setProject] = useState(initialProject && /^([0-9a-f]{32}|none)$/.test(initialProject) ? initialProject : "ALL");
  const deferredQ = useDeferredValue(q);
  const { data: projects } = useAsync(() => listProjects({ status: "ALL" }), []);
  const { data, error, loading, reload } = useAsync(() => listMeetings({ q: deferredQ, from, to, status, project }), [deferredQ, from, to, status, project], {
    pollMs: 3000,
    shouldPoll: (d) => !!d?.some((m) => isProcessing(m.status)),
  });
  const filtered = !!(q || from || to || status !== "ALL" || project !== "ALL");
  const reset = () => {
    setQ("");
    setFrom("");
    setTo("");
    setStatus("ALL");
    setProject("ALL");
  };

  return (
    <>
      <PageHeader
        title="회의록"
        description="제목·참석자·안건·회의 내용으로 검색할 수 있습니다. 행을 누르면 회의록을 엽니다."
        actions={
          <Button asChild variant="primary">
            <Link href="/meetings/new">
              <Plus />새 회의록
            </Link>
          </Button>
        }
      />
      <DataTable
        columns={columns}
        data={data ?? []}
        getRowId={(m) => m.id}
        onRowClick={(m) => router.push(`/meetings/${m.id}`)}
        loading={loading && !data}
        error={error?.message}
        onRetry={reload}
        caption="회의 목록"
        toolbar={
          <>
            <SearchBar value={q} onValueChange={setQ} slashShortcut placeholder="제목, 참석자, 회의 내용" aria-label="회의 검색" />
            <span className="flex items-center gap-1">
              <Input type="date" className="w-36" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} aria-label="시작일" />
              <span className="text-muted-foreground">–</span>
              <Input type="date" className="w-36" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} aria-label="종료일" />
            </span>
            <NativeSelect className="w-auto" value={status} onChange={(e) => setStatus(e.target.value as JobStatus | "ALL")} aria-label="상태">
              <option value="ALL">전체 상태</option>
              {JOB_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {JOB_STATUS_LABEL[s]}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect className="w-auto max-w-48" value={project} onChange={(e) => setProject(e.target.value)} aria-label="프로젝트">
              <option value="ALL">전체 프로젝트</option>
              <option value="none">프로젝트 없음</option>
              {projects?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.project_code} · {p.name}
                </option>
              ))}
            </NativeSelect>
            {filtered && (
              <Button variant="ghost" size="sm" onClick={reset}>
                초기화
              </Button>
            )}
            {data && <span className="tabular text-small text-muted-foreground">{data.length}건</span>}
          </>
        }
        empty={
          filtered
            ? { title: "조건에 맞는 회의가 없습니다", description: "검색어나 필터를 바꿔 보세요." }
            : {
                title: "아직 회의가 없습니다",
                action: (
                  <Button asChild variant="primary" size="sm">
                    <Link href="/meetings/new">
                      <Plus />첫 회의록 만들기
                    </Link>
                  </Button>
                ),
              }
        }
      />
    </>
  );
}

export default function MeetingsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <MeetingsView />
    </Suspense>
  );
}
