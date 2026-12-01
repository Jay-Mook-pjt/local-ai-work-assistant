"use client";

// Role-based workspace PHASE 4 — My Tasks (PHASE0-analysis.md §8.2). Everything assigned to me across the projects I can
// see (or the sidebar's project): WBS items, meeting tasks, defects, test runs. List or board; status changes go
// through each record's own API (MoveMenu). GET /api/workspace/my-work.

import { LayoutList, Columns3 } from "lucide-react";
import { useState } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { Badge, Checkbox, NativeSelect, PageHeader, Panel, ProgressBar, SearchBar, StatusBadge, Tabs, cn } from "@/components/ui";
import { MoveMenu } from "@/components/workspace/MoveMenu";
import { DashboardError, DashboardLoading, Due, Empty } from "@/components/workspace/parts";
import { useAsync } from "@/hooks/useAsync";
import { COLUMNS, COLUMN_LABEL, DEFAULT_FILTER, KIND_LABEL, PRIORITY_LABEL, applyTaskFilter, type TaskFilter } from "@/lib/workspaceView";
import { getMyWork } from "@/services/workspace";
import type { WorkItem } from "@/types/workspace";

type View = "list" | "board";

function Meta({ i }: { i: WorkItem }) {
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-caption text-muted-foreground">
      <span className="font-mono">{i.project_code}</span>
      {i.priority && <span>우선순위 {PRIORITY_LABEL[i.priority] ?? i.priority}</span>}
      {i.severity_label && <span>심각도 {i.severity_label}</span>}
      {i.by_name && <span title="회의록의 담당자 이름이 구성원 한 명과 같아 연결했습니다. PM·PL이 계정을 지정할 수 있습니다.">이름 기준</span>}
    </p>
  );
}

function ListRow({ i, today, onMoved }: { i: WorkItem; today: string; onMoved: () => void }) {
  return (
    <li className="flex min-h-12 flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 sm:flex-nowrap">
      <Badge tone="outline" className="w-16 shrink-0 justify-center">
        {KIND_LABEL[i.kind]}
      </Badge>
      <a href={i.href} className="min-w-0 flex-1 hover:underline">
        <p className="truncate font-medium">{i.title}</p>
        <Meta i={i} />
      </a>
      {i.kind === "WBS" && i.progress !== undefined && <ProgressBar value={i.progress} className="hidden w-24 shrink-0 md:flex" label={`${i.title} 진척`} />}
      <span className="w-16 shrink-0 text-right">
        <Due due={i.due} today={today} />
      </span>
      <span className="flex w-32 shrink-0 justify-end">
        {i.moves.length ? <MoveMenu item={i} onMoved={onMoved} /> : i.status_label && <StatusBadge status={i.status} label={i.status_label} />}
      </span>
    </li>
  );
}

function Card({ i, today, onMoved }: { i: WorkItem; today: string; onMoved: () => void }) {
  return (
    <li className="space-y-2 rounded-sm border border-border bg-surface p-3">
      <div className="flex items-start gap-2">
        <a href={i.href} className="min-w-0 flex-1 hover:underline">
          <p className="line-clamp-2 text-body font-medium">{i.title}</p>
        </a>
        <Badge tone="outline" className="shrink-0">
          {KIND_LABEL[i.kind]}
        </Badge>
      </div>
      <Meta i={i} />
      <div className="flex items-center justify-between gap-2">
        <Due due={i.due} today={today} />
        {i.moves.length ? <MoveMenu item={i} onMoved={onMoved} /> : i.status_label && <StatusBadge status={i.status} label={i.status_label} />}
      </div>
    </li>
  );
}

export default function MyTasksPage() {
  const { current } = useCurrentProject();
  const [view, setView] = useState<View>("list");
  const [f, setF] = useState<TaskFilter>(DEFAULT_FILTER);
  const [withDone, setWithDone] = useState(false);
  const data = useAsync(() => getMyWork(current?.id, withDone || view === "board"), [current?.id, withDone, view]);
  const d = data.data;
  const today = d?.today ?? "";
  const set = <K extends keyof TaskFilter>(k: K, v: TaskFilter[K]) => setF((x) => ({ ...x, [k]: v }));
  const items = d ? applyTaskFilter(d.items, view === "board" ? { ...f, status: "all" } : f, today) : [];
  const filtered = JSON.stringify(f) !== JSON.stringify(DEFAULT_FILTER);

  return (
    <>
      <PageHeader
        title="내 업무"
        description={`나에게 배정된 WBS · 회의 업무 · 결함 · 테스트 차수 · ${current ? current.name : "볼 수 있는 모든 프로젝트"}`}
        actions={
          <Tabs<View>
            variant="segmented"
            label="보기"
            value={view}
            onChange={setView}
            tabs={[
              { id: "list", label: "목록" },
              { id: "board", label: "보드" },
            ]}
          />
        }
      />
      <Panel bodyClassName="p-0" className="mb-4">
        <div className="flex flex-wrap items-center gap-2 px-3 py-2">
          <SearchBar value={f.q} onValueChange={(v) => set("q", v)} slashShortcut placeholder="제목, 프로젝트 코드" aria-label="내 업무 검색" />
          {view === "list" && (
            <NativeSelect className="w-auto" value={f.status} onChange={(e) => set("status", e.target.value as TaskFilter["status"])} aria-label="상태">
              <option value="open">미완료</option>
              {COLUMNS.map((c) => (
                <option key={c} value={c}>
                  {COLUMN_LABEL[c]}
                </option>
              ))}
              <option value="all">전체</option>
            </NativeSelect>
          )}
          <NativeSelect className="w-auto" value={f.kind} onChange={(e) => set("kind", e.target.value as TaskFilter["kind"])} aria-label="종류">
            <option value="all">전체 종류</option>
            {(["WBS", "TASK", "DEFECT", "TEST"] as const).map((k) => (
              <option key={k} value={k}>
                {KIND_LABEL[k]}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect className="w-auto" value={f.priority} onChange={(e) => set("priority", e.target.value as TaskFilter["priority"])} aria-label="우선순위">
            <option value="all">전체 우선순위</option>
            {(["URGENT", "HIGH", "MEDIUM", "LOW"] as const).map((p) => (
              <option key={p} value={p}>
                {PRIORITY_LABEL[p]}
              </option>
            ))}
            <option value="none">우선순위 없음</option>
          </NativeSelect>
          <NativeSelect className="w-auto" value={f.due} onChange={(e) => set("due", e.target.value as TaskFilter["due"])} aria-label="마감">
            <option value="all">전체 마감</option>
            <option value="overdue">지연</option>
            <option value="today">오늘</option>
            <option value="week">이번 주</option>
            <option value="none">마감 없음</option>
          </NativeSelect>
          <NativeSelect className="w-auto" value={f.sort} onChange={(e) => set("sort", e.target.value as TaskFilter["sort"])} aria-label="정렬">
            <option value="due">마감순</option>
            <option value="priority">우선순위순</option>
            <option value="project">프로젝트순</option>
            <option value="title">제목순</option>
          </NativeSelect>
          {view === "list" && (
            <label className="flex items-center gap-1.5 text-small text-foreground-secondary">
              <Checkbox checked={withDone} onCheckedChange={(v) => setWithDone(!!v)} aria-label="최근 완료 포함" />
              최근 30일 완료 포함
            </label>
          )}
          {filtered && (
            <button type="button" className="text-small text-primary hover:underline" onClick={() => setF(DEFAULT_FILTER)}>
              초기화
            </button>
          )}
          {d && <span className="tabular ml-auto text-small text-muted-foreground">{items.length}건</span>}
        </div>
      </Panel>

      {data.error && !d ? (
        <DashboardError message={data.error.message} onRetry={data.reload} />
      ) : !d ? (
        <DashboardLoading />
      ) : view === "list" ? (
        <Panel bodyClassName="p-0">
          <ul className="divide-y divide-border">
            {items.map((i) => (
              <ListRow key={`${i.kind}-${i.id}`} i={i} today={today} onMoved={data.reload} />
            ))}
          </ul>
          {!items.length && <Empty>{d.items.length ? "조건에 맞는 업무가 없습니다." : "나에게 배정된 업무가 없습니다."}</Empty>}
        </Panel>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          {COLUMNS.map((c) => {
            const col = items.filter((i) => i.column === c);
            return (
              <section key={c} aria-label={COLUMN_LABEL[c]} className="min-w-0 rounded-md border border-border bg-surface-muted p-2">
                <h2 className="flex items-center gap-2 px-1 pb-2 text-small font-semibold">
                  {COLUMN_LABEL[c]}
                  <span className="tabular font-normal text-muted-foreground">{col.length}</span>
                  {c === "DONE" && <span className="font-normal text-muted-foreground">· 30일</span>}
                </h2>
                <ul className={cn("space-y-2", !col.length && "py-6 text-center text-small text-muted-foreground")}>
                  {col.map((i) => (
                    <Card key={`${i.kind}-${i.id}`} i={i} today={today} onMoved={data.reload} />
                  ))}
                  {!col.length && <li>없음</li>}
                </ul>
              </section>
            );
          })}
        </div>
      )}
      <p className="mt-3 flex items-center gap-1.5 text-caption text-muted-foreground">
        {view === "list" ? <LayoutList className="size-3.5" aria-hidden /> : <Columns3 className="size-3.5" aria-hidden />}
        상태는 각 기록의 권한대로 바뀝니다. 결함 확인 · 종료, 테스트 차수는 해당 화면에서 처리합니다.
      </p>
    </>
  );
}
