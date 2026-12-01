"use client";

import Link from "next/link";
import { Suspense, useDeferredValue, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Loading, MaybeUnknown } from "@/components/common/ui";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import {
  Badge,
  Button,
  Callout,
  Checkbox,
  DataTable,
  FormField,
  Input,
  NativeSelect,
  PageHeader,
  SearchBar,
  Sheet,
  StatusBadge,
  cn,
  notify,
  type ColumnDef,
  type Tone,
} from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { DISPLAY_STATUS_LABEL, HISTORY_FIELD_LABEL, HISTORY_SOURCE_LABEL, MENTION_KIND_LABEL, PRIORITY_LABEL, historyValue } from "@/lib/task";
import { getAccess, listMembers } from "@/services/si";
import { listAssignees, listTasks, taskHistory, taskTimeline, updateTask } from "@/services/tasks";
import type { Member } from "@/types/si";
import { DISPLAY_STATUSES, PRIORITIES, type DisplayStatus, type Priority, type Task, type TaskFilters, type TaskUpdate } from "@/types/task";

// PHASE 5: a read-only table; a row opens the side sheet where the task is edited (same API, PUT /api/tasks/{id}).
const STATUS_TONE: Record<DisplayStatus, Tone> = { TODO: "neutral", IN_PROGRESS: "info", BLOCKED: "warning", COMPLETED: "success", CANCELLED: "outline" };

function History({ id, names = {} }: { id: string; names?: Record<string, string> }) {
  const { data, error } = useAsync(() => taskHistory(id), [id]);
  if (error) return <p className="text-caption text-danger-text">{error.message}</p>;
  if (!data) return <Loading label="이력 불러오는 중…" />;
  if (!data.length) return <p className="text-caption text-muted-foreground">변경 이력이 없습니다.</p>;
  return (
    <ul className="space-y-1.5 text-caption">
      {data.map((h) => (
        <li key={h.id}>
          <span className="tabular text-muted-foreground">{formatDateTime(h.created_at)}</span> · {HISTORY_FIELD_LABEL[h.field] ?? h.field}{" "}
          <span className="line-through opacity-70">{accountOr(h.field, h.old_value, names)}</span> → <b>{accountOr(h.field, h.new_value, names)}</b>{" "}
          <span className="text-muted-foreground">
            ({h.changed_by}, {HISTORY_SOURCE_LABEL[h.source] ?? h.source})
          </span>
          {h.evidence && <p className="pl-4 text-muted-foreground">근거: {h.evidence}</p>}
        </li>
      ))}
    </ul>
  );
}

const accountOr = (field: string, v: string | null, names: Record<string, string>) =>
  field === "assignee_user_id" ? (v ? (names[v] ?? "다른 계정") : "연결 안 됨") : historyValue(field, v);

/** Role-based workspace PHASE 4: which account the task belongs to. PM / PL (task.edit) link a project member; otherwise
 *  the name from the minutes counts when it matches exactly one member ("이름 기준"). */
function AccountField({ t, busy, save, members, canLink }: { t: Task; busy: boolean; save: (b: TaskUpdate, what: string) => Promise<void>; members: Member[] | null; canLink: boolean }) {
  const state =
    t.assignee_link === "ACCOUNT" ? `${t.assignee_account} · 계정 연결됨` : t.assignee_link === "NAME" ? `${t.assignee_account} · 이름 기준` : t.project ? "연결된 계정 없음" : "프로젝트 없는 업무";
  return (
    <FormField
      id="ts-account"
      label="담당 계정"
      className="sm:col-span-2"
      hint={canLink ? "내 업무 · 대시보드는 이 계정 기준입니다. 이름 기준은 프로젝트 구성원 한 명과 이름이 같을 때만 적용됩니다." : state}
    >
      {canLink && members ? (
        <NativeSelect
          id="ts-account"
          value={t.assignee_link === "ACCOUNT" ? (t.assignee_user_id ?? "") : ""}
          disabled={busy}
          onChange={(e) => void save(e.target.value ? { assignee_user_id: e.target.value } : { clear: ["assignee_user_id"] }, "담당 계정")}
        >
          <option value="">{t.assignee_link === "NAME" ? `연결 안 함 (이름 기준: ${t.assignee_account})` : "연결 안 함"}</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name ?? m.username ?? ""} · {m.role_label}
            </option>
          ))}
        </NativeSelect>
      ) : (
        <p className="text-body">{state}</p>
      )}
    </FormField>
  );
}

/** PI-4: the same work across meetings — linked tasks and where it was talked about (records only). */
function Timeline({ id }: { id: string }) {
  const { data, error } = useAsync(() => taskTimeline(id), [id]);
  if (error) return <p className="text-caption text-danger-text">{error.message}</p>;
  if (!data) return <Loading label="회의별 흐름 불러오는 중…" />;
  if (data.chain.length <= 1 && data.mentions.length <= 1) return <p className="text-caption text-muted-foreground">다른 회의에서 이어서 언급된 기록이 없습니다.</p>;
  return (
    <div className="space-y-2 text-caption">
      <p className="text-muted-foreground">
        {data.meetings_mentioned}개 회의에서 언급{data.completed ? " · 완료 보고 있음" : ""}
      </p>
      <ol className="space-y-1.5 border-l border-border pl-3">
        {data.chain.map((c) => (
          <li key={c.id} className={cn(c.current && "font-medium")}>
            <Link href={`/meetings/${c.meeting_id}`} className="hover:text-primary">
              <span className="tabular">{formatDate(c.meeting_date)}</span> {c.meeting_title}
            </Link>
            <span className="text-muted-foreground">
              {" "}
              · 담당 {c.assignee} · 기한 {c.deadline}
              {c.due_date ? ` (마감일 ${c.due_date})` : ""}
              {c.current ? " · 이 업무" : ""}
            </span>
          </li>
        ))}
      </ol>
      {data.mentions.length > 0 && (
        <details>
          <summary className="cursor-pointer text-primary">회의 언급 {data.mentions.length}건</summary>
          <ul className="mt-1 space-y-1">
            {data.mentions.map((m, i) => (
              <li key={i}>
                <span className="tabular text-muted-foreground">{m.meeting_date ? formatDate(m.meeting_date) : "-"}</span> {MENTION_KIND_LABEL[m.kind] ?? m.kind}
                {m.status_text ? ` · ${m.status_text}` : ""}
                {m.evidence && <p className="pl-4 text-muted-foreground">“{m.evidence}”</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** Badges under a task title: overdue, needs a check, possible duplicate, continued, repeated (records only). */
function TaskFlags({ t }: { t: Task }) {
  const flags = [
    t.is_overdue && <Badge key="o" tone="danger" dot>지연</Badge>,
    t.status === "UNKNOWN" && <Badge key="u" tone="warning">확인 필요</Badge>,
    t.possible_duplicates.length > 0 && <Badge key="d" tone="warning">중복 가능 {t.possible_duplicates.length}</Badge>,
    t.related_action_item_id && <Badge key="r" tone="primary">이전 업무 이어서</Badge>,
    t.repeated_meetings ? <Badge key="m" tone="warning">{t.repeated_meetings}회 회의에서 미완료</Badge> : null,
  ].filter(Boolean);
  return flags.length ? <div className="mt-1 flex flex-wrap gap-1">{flags}</div> : null;
}

/** Side sheet: every field is saved on change, exactly as the inline controls did before (one PUT per change). */
function TaskSheet({ t, onClose, onSaved }: { t: Task | null; onClose: () => void; onSaved: (t: Task) => void }) {
  const [busy, setBusy] = useState(false);
  const [rev, setRev] = useState(0); // reload history after a change
  const [assignee, setAssignee] = useState("");
  const [reason, setReason] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  if (t && shown !== t.id) {
    setShown(t.id);
    setAssignee(t.assignee);
    setReason(t.blocked_reason ?? "");
  }
  const pid = t?.project?.id ?? null;
  const access = useAsync(() => (pid ? getAccess(pid) : Promise.resolve(null)), [pid]);
  const canLink = !!access.data?.permissions?.includes("task.edit");
  const members = useAsync(() => (pid && canLink ? listMembers(pid) : Promise.resolve(null)), [pid, canLink]);
  const names: Record<string, string> = Object.fromEntries((members.data ?? []).map((m) => [m.user_id, m.display_name ?? m.username ?? ""]));
  const save = async (body: TaskUpdate, what: string) => {
    if (!t) return;
    setBusy(true);
    try {
      onSaved(await updateTask(t.id, body));
      setRev((r) => r + 1);
      notify.success(`${what}을(를) 저장했습니다`);
    } catch (e) {
      notify.error(`${what}을(를) 저장하지 못했습니다`, e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Sheet open={!!t} onClose={onClose} title={t?.task ?? ""} description={t ? `${formatDate(t.meeting_date)} ${t.meeting_title}${t.project ? ` · ${t.project.project_code}` : ""}` : undefined} width="lg">
      {t && (
        <div className="space-y-5">
          <TaskFlags t={t} />
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField id="ts-status" label="상태">
              <NativeSelect id="ts-status" value={t.display_status} disabled={busy} onChange={(e) => void save({ status: e.target.value as DisplayStatus }, "상태")}>
                {DISPLAY_STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {DISPLAY_STATUS_LABEL[s]}
                  </option>
                ))}
              </NativeSelect>
            </FormField>
            <FormField id="ts-priority" label="우선순위">
              <NativeSelect
                id="ts-priority"
                value={t.priority ?? ""}
                disabled={busy}
                onChange={(e) => void save(e.target.value ? { priority: e.target.value as Priority } : { clear: ["priority"] }, "우선순위")}
              >
                <option value="">-</option>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </NativeSelect>
            </FormField>
            <FormField id="ts-due" label="마감일" hint={<>회의 발언: <MaybeUnknown value={t.deadline} /></>}>
              <Input
                id="ts-due"
                type="date"
                value={t.due_date ?? ""}
                disabled={busy}
                onChange={(e) => void save(e.target.value ? { due_date: e.target.value } : { clear: ["due_date"] }, "마감일")}
              />
            </FormField>
            <FormField id="ts-start" label="시작일">
              <Input
                id="ts-start"
                type="date"
                value={t.start_date ?? ""}
                max={t.due_date ?? undefined}
                disabled={busy}
                onChange={(e) => void save(e.target.value ? { start_date: e.target.value } : { clear: ["start_date"] }, "시작일")}
              />
            </FormField>
            <FormField id="ts-assignee" label="담당자" className="sm:col-span-2">
              <div className="flex gap-2">
                <Input id="ts-assignee" value={assignee} maxLength={200} onChange={(e) => setAssignee(e.target.value)} />
                <Button disabled={busy || !assignee.trim() || assignee === t.assignee} onClick={() => void save({ assignee }, "담당자")}>
                  저장
                </Button>
              </div>
            </FormField>
            <AccountField t={t} busy={busy} save={save} members={members.data ?? null} canLink={canLink} />
            {t.display_status === "BLOCKED" && (
              <FormField id="ts-reason" label="보류 사유" className="sm:col-span-2">
                <div className="flex gap-2">
                  <Input id="ts-reason" value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
                  <Button disabled={busy || reason === (t.blocked_reason ?? "")} onClick={() => void save(reason ? { blocked_reason: reason } : { clear: ["blocked_reason"] }, "보류 사유")}>
                    저장
                  </Button>
                </div>
              </FormField>
            )}
          </div>

          {t.evidence && (
            <div>
              <p className="mb-1.5 text-small font-medium">근거 발언</p>
              <p className="rounded-sm bg-surface-muted px-3 py-2 text-small text-foreground-secondary">
                &ldquo;{t.evidence}&rdquo;{" "}
                {t.timestamp !== "미확인" && (
                  <Link href={`/meetings/${t.meeting_id}?tab=transcript`} className="font-mono text-primary">
                    {t.timestamp}
                  </Link>
                )}
              </p>
            </div>
          )}

          {t.possible_duplicates.length > 0 && (
            <Callout tone="warning" title="같은 일로 보이는 미완료 업무">
              <ul className="list-disc pl-5">
                {t.possible_duplicates.map((d) => (
                  <li key={d.id}>
                    {d.task} —{" "}
                    <Link href={`/meetings/${d.meeting_id}`} className="underline">
                      {formatDate(d.meeting_date)} {d.meeting_title}
                    </Link>
                  </li>
                ))}
              </ul>
            </Callout>
          )}

          <div>
            <p className="mb-1.5 text-small font-medium">변경 이력</p>
            <History key={rev} id={t.id} names={names} />
          </div>
          <div>
            <p className="mb-1.5 text-small font-medium">회의별 흐름</p>
            <Timeline key={`tl-${rev}`} id={t.id} />
          </div>
        </div>
      )}
    </Sheet>
  );
}

const columns: ColumnDef<Task, unknown>[] = [
  {
    id: "task",
    header: "업무",
    accessorFn: (t) => t.task,
    cell: (c) => {
      const t = c.row.original;
      return (
        <div className="min-w-0 py-2 whitespace-normal">
          <p className="font-medium">{t.task}</p>
          <p className="mt-0.5 text-caption text-muted-foreground">
            {t.project && <span className="mr-1 font-mono">{t.project.project_code}</span>}
            {formatDate(t.meeting_date)} {t.meeting_title}
          </p>
          <TaskFlags t={t} />
        </div>
      );
    },
  },
  { id: "assignee", header: "담당자", accessorFn: (t) => t.assignee, meta: { width: "120px" }, cell: (c) => <span className="whitespace-nowrap"><MaybeUnknown value={c.row.original.assignee} /></span> },
  {
    id: "due",
    header: "마감일",
    accessorFn: (t) => t.due_date ?? "9999",
    meta: { width: "140px", headerTitle: "마감일은 사용자가 정한 날짜, ‘발언’은 회의에서 말한 기한" },
    cell: (c) => {
      const t = c.row.original;
      return (
        <div className="whitespace-nowrap">
          {t.due_date ? <span className={cn("tabular", t.is_overdue && "font-medium text-danger-text")}>{formatDate(t.due_date)}</span> : <span className="text-muted-foreground">–</span>}
          <p className="text-caption text-muted-foreground">
            발언 <MaybeUnknown value={t.deadline} />
          </p>
        </div>
      );
    },
  },
  {
    id: "priority",
    header: "우선순위",
    accessorFn: (t) => (t.priority ? PRIORITIES.indexOf(t.priority) : 99),
    meta: { width: "88px" },
    cell: (c) => (c.row.original.priority ? PRIORITY_LABEL[c.row.original.priority] : <span className="text-muted-foreground">–</span>),
  },
  {
    id: "status",
    header: "상태",
    accessorFn: (t) => t.display_status,
    meta: { width: "96px" },
    cell: (c) => <StatusBadge status={c.row.original.display_status} label={DISPLAY_STATUS_LABEL[c.row.original.display_status]} tone={STATUS_TONE[c.row.original.display_status]} />,
  },
];

function TasksView() {
  // ?overdue=1 / ?project=<id> (e.g. links from the dashboard and the sidebar) preset the filters
  const params = useSearchParams();
  const [f, setF] = useState<TaskFilters>(() => {
    const project = params.get("project");
    return { status: "OPEN", overdue: params.get("overdue") === "1" || undefined, project: project && /^([0-9a-f]{32}|none)$/.test(project) ? project : undefined };
  });
  const q = useDeferredValue(f.q ?? "");
  const key = JSON.stringify({ ...f, q });
  const { data, error, loading, setData, reload } = useAsync(() => listTasks({ ...f, q }), [key]);
  const { data: people } = useAsync(() => listAssignees(f.project || undefined), [f.project]);
  const [openId, setOpenId] = useState<string | null>(null);
  const set = (patch: Partial<TaskFilters>) => setF((o) => ({ ...o, ...patch }));
  const overdue = data?.filter((t) => t.is_overdue).length ?? 0;
  const open = data?.find((t) => t.id === openId) ?? null;
  return (
    <>
      <PageHeader title="업무" description="모든 프로젝트의 후속 업무를 담당자·마감일·상태로 관리합니다. 행을 누르면 편집하고, 변경은 이력으로 남습니다." />
      <DataTable
        columns={columns}
        data={data ?? []}
        getRowId={(t) => t.id}
        onRowClick={(t) => setOpenId(t.id)}
        activeRowId={openId}
        loading={loading && !data}
        error={error?.message}
        onRetry={reload}
        density="comfortable"
        caption="업무 목록"
        toolbar={
          <>
            <SearchBar value={f.q ?? ""} onValueChange={(v) => set({ q: v })} slashShortcut placeholder="업무, 담당자, 회의 제목" aria-label="업무 검색" />
            <ProjectFilter value={f.project ?? ""} onChange={(project) => set({ project, assignee: "" })} className="h-8 w-auto max-w-48 rounded-sm border border-border-strong bg-surface px-2 text-body text-foreground" />
            <NativeSelect className="w-auto" value={f.status} onChange={(e) => set({ status: e.target.value as TaskFilters["status"] })} aria-label="상태">
              <option value="OPEN">미완료 전체</option>
              <option value="ALL">모든 상태</option>
              {DISPLAY_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {DISPLAY_STATUS_LABEL[s]}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect className="w-auto max-w-40" value={f.assignee ?? ""} onChange={(e) => set({ assignee: e.target.value })} aria-label="담당자">
              <option value="">전체 담당자</option>
              {people?.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </NativeSelect>
            <span className="flex items-center gap-1">
              <Input type="date" className="w-36" value={f.due_from ?? ""} onChange={(e) => set({ due_from: e.target.value })} aria-label="마감일 시작" />
              <span className="text-muted-foreground">–</span>
              <Input type="date" className="w-36" value={f.due_to ?? ""} onChange={(e) => set({ due_to: e.target.value })} aria-label="마감일 끝" />
            </span>
            <label className="flex items-center gap-2 text-body whitespace-nowrap">
              <Checkbox checked={!!f.overdue} onCheckedChange={(v) => set({ overdue: v === true })} aria-label="지연만" />
              지연만
            </label>
            {data && (
              <span className="tabular text-small text-muted-foreground">
                {data.length}건{overdue > 0 && <span className="ml-1.5 text-danger-text">지연 {overdue}</span>}
              </span>
            )}
          </>
        }
        empty={{ title: "조건에 맞는 업무가 없습니다", description: "필터를 바꿔 보세요." }}
      />
      <TaskSheet t={open} onClose={() => setOpenId(null)} onSaved={(nt) => data && setData(data.map((x) => (x.id === nt.id ? nt : x)))} />
    </>
  );
}

export default function TasksPage() {
  return (
    <Suspense fallback={<Loading />}>
      <TasksView />
    </Suspense>
  );
}
