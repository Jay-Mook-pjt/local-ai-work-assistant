"use client";

import Link from "next/link";
import { Suspense, useDeferredValue, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Icon } from "@/components/common/Icon";
import { Alert, Badge, Button, Card, EmptyState, Loading, MaybeUnknown, PageHeader, cx } from "@/components/common/ui";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { DISPLAY_STATUS_LABEL, HISTORY_FIELD_LABEL, HISTORY_SOURCE_LABEL, MENTION_KIND_LABEL, PRIORITY_LABEL, historyValue } from "@/lib/task";
import { listAssignees, listTasks, taskHistory, taskTimeline, updateTask } from "@/services/tasks";
import { DISPLAY_STATUSES, PRIORITIES, type DisplayStatus, type Priority, type Task, type TaskFilters, type TaskUpdate } from "@/types/task";

const STATUS_TONE: Record<DisplayStatus, string> = {
  TODO: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  IN_PROGRESS: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  BLOCKED: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  COMPLETED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  CANCELLED: "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};

function History({ id }: { id: string }) {
  const { data, error } = useAsync(() => taskHistory(id), [id]);
  if (error) return <p className="text-xs text-red-600">{error.message}</p>;
  if (!data) return <Loading label="이력 불러오는 중…" />;
  if (!data.length) return <p className="muted text-xs">변경 이력이 없습니다.</p>;
  return (
    <ul className="space-y-1 text-xs">
      {data.map((h) => (
        <li key={h.id}>
          <span className="muted tabular-nums">{formatDateTime(h.created_at)}</span> · {HISTORY_FIELD_LABEL[h.field] ?? h.field}{" "}
          <span className="line-through opacity-70">{historyValue(h.field, h.old_value)}</span> → <b>{historyValue(h.field, h.new_value)}</b>{" "}
          <span className="muted">
            ({h.changed_by}, {HISTORY_SOURCE_LABEL[h.source] ?? h.source})
          </span>
          {h.evidence && <p className="muted pl-4">근거: {h.evidence}</p>}
        </li>
      ))}
    </ul>
  );
}

/** PI-4: the same work across meetings — linked tasks and where it was talked about (records only). */
function Timeline({ id }: { id: string }) {
  const { data, error } = useAsync(() => taskTimeline(id), [id]);
  if (error) return <p className="text-xs text-red-600">{error.message}</p>;
  if (!data) return <Loading label="회의별 흐름 불러오는 중…" />;
  if (data.chain.length <= 1 && data.mentions.length <= 1) return <p className="muted text-xs">다른 회의에서 이어서 언급된 기록이 없습니다.</p>;
  return (
    <div className="space-y-2 text-xs">
      <p className="muted">
        {data.meetings_mentioned}개 회의에서 언급{data.completed ? " · 완료 보고 있음" : ""}
      </p>
      <ol className="space-y-1.5 border-l border-slate-200 pl-3 dark:border-slate-700">
        {data.chain.map((c) => (
          <li key={c.id} className={cx(c.current && "font-medium")}>
            <Link href={`/meetings/${c.meeting_id}`} className="hover:text-indigo-600">
              <span className="tabular-nums">{formatDate(c.meeting_date)}</span> {c.meeting_title}
            </Link>
            <span className="muted">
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
          <summary className="cursor-pointer text-indigo-600 dark:text-indigo-400">회의 언급 {data.mentions.length}건</summary>
          <ul className="mt-1 space-y-1">
            {data.mentions.map((m, i) => (
              <li key={i}>
                <span className="muted tabular-nums">{m.meeting_date ? formatDate(m.meeting_date) : "-"}</span> {MENTION_KIND_LABEL[m.kind] ?? m.kind}
                {m.status_text ? ` · ${m.status_text}` : ""}
                {m.evidence && <p className="muted pl-4">“{m.evidence}”</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function TaskRow({ t, onSaved }: { t: Task; onSaved: (t: Task) => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [assignee, setAssignee] = useState(t.assignee);
  const [reason, setReason] = useState(t.blocked_reason ?? "");
  const [rev, setRev] = useState(0); // reload history after a change
  const save = async (body: TaskUpdate) => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await updateTask(t.id, body));
      setRev((r) => r + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <tr className={cx("align-top", t.is_overdue && "bg-red-50/50 dark:bg-red-500/5")}>
        <td className="py-2.5 pr-3 pl-5">
          <p className="font-medium">{t.task}</p>
          <p className="muted mt-0.5 text-xs">
            {t.project && <span className="mr-1 font-mono">{t.project.project_code}</span>}
            <Link href={`/meetings/${t.meeting_id}`} className="hover:text-indigo-600">
              {formatDate(t.meeting_date)} {t.meeting_title}
            </Link>
          </p>
          <div className="mt-1 flex flex-wrap gap-1">
            {t.is_overdue && <Badge className="bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300">지연</Badge>}
            {t.status === "UNKNOWN" && <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">확인 필요</Badge>}
            {t.possible_duplicates.length > 0 && (
              <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">중복 가능 {t.possible_duplicates.length}</Badge>
            )}
            {t.related_action_item_id && <Badge className="bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300">이전 업무 이어서</Badge>}
            {t.repeated_meetings ? (
              <Badge className="bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300">{t.repeated_meetings}회 회의에서 미완료</Badge>
            ) : null}
          </div>
        </td>
        <td className="py-2.5 pr-3 whitespace-nowrap">
          <MaybeUnknown value={t.assignee} />
        </td>
        <td className="py-2.5 pr-3">
          <input
            type="date"
            className="field w-36 py-1 text-xs"
            value={t.due_date ?? ""}
            disabled={busy}
            onChange={(e) => void save(e.target.value ? { due_date: e.target.value } : { clear: ["due_date"] })}
            aria-label={`${t.task} 마감일`}
          />
          <p className="muted mt-0.5 text-xs" title="회의에서 말한 기한">
            발언: <MaybeUnknown value={t.deadline} />
          </p>
        </td>
        <td className="py-2.5 pr-3">
          <select
            className="field w-24 py-1 text-xs"
            value={t.priority ?? ""}
            disabled={busy}
            onChange={(e) => void save(e.target.value ? { priority: e.target.value as Priority } : { clear: ["priority"] })}
            aria-label={`${t.task} 우선순위`}
          >
            <option value="">-</option>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {PRIORITY_LABEL[p]}
              </option>
            ))}
          </select>
        </td>
        <td className="py-2.5 pr-3">
          <select
            className={cx("field w-28 py-1 text-xs", STATUS_TONE[t.display_status])}
            value={t.display_status}
            disabled={busy}
            onChange={(e) => void save({ status: e.target.value as DisplayStatus })}
            aria-label={`${t.task} 상태`}
          >
            {DISPLAY_STATUSES.map((s) => (
              <option key={s} value={s}>
                {DISPLAY_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </td>
        <td className="py-2.5 pr-5 text-right">
          <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? "접기" : "상세"}
          </Button>
        </td>
      </tr>
      {(open || error) && (
        <tr>
          <td colSpan={6} className="bg-slate-50 px-5 py-3 dark:bg-slate-800/40">
            {error && (
              <div className="mb-2">
                <Alert title={error} />
              </div>
            )}
            {open && (
              <div className="grid gap-4 text-sm lg:grid-cols-2">
                <div className="space-y-2">
                  {t.evidence && (
                    <p className="muted text-xs">
                      근거 발언: &ldquo;{t.evidence}&rdquo;{" "}
                      {t.timestamp !== "미확인" && (
                        <Link href={`/meetings/${t.meeting_id}?tab=transcript`} className="font-mono text-indigo-600">
                          {t.timestamp}
                        </Link>
                      )}
                    </p>
                  )}
                  <label className="block text-xs">
                    담당자
                    <div className="mt-1 flex gap-2">
                      <input className="field py-1 text-xs" value={assignee} maxLength={200} onChange={(e) => setAssignee(e.target.value)} />
                      <Button variant="secondary" className="px-2 py-1 text-xs" disabled={busy || !assignee.trim() || assignee === t.assignee} onClick={() => void save({ assignee })}>
                        저장
                      </Button>
                    </div>
                  </label>
                  <label className="block text-xs">
                    시작일
                    <input
                      type="date"
                      className="field mt-1 w-40 py-1 text-xs"
                      value={t.start_date ?? ""}
                      max={t.due_date ?? undefined}
                      onChange={(e) => void save(e.target.value ? { start_date: e.target.value } : { clear: ["start_date"] })}
                    />
                  </label>
                  {t.display_status === "BLOCKED" && (
                    <label className="block text-xs">
                      보류 사유
                      <div className="mt-1 flex gap-2">
                        <input className="field py-1 text-xs" value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
                        <Button variant="secondary" className="px-2 py-1 text-xs" disabled={busy || reason === (t.blocked_reason ?? "")} onClick={() => void save(reason ? { blocked_reason: reason } : { clear: ["blocked_reason"] })}>
                          저장
                        </Button>
                      </div>
                    </label>
                  )}
                  {t.possible_duplicates.length > 0 && (
                    <div className="text-xs text-amber-700 dark:text-amber-400">
                      같은 일로 보이는 미완료 업무:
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
                    </div>
                  )}
                </div>
                <div>
                  <p className="mb-1 text-xs font-semibold">변경 이력</p>
                  <History key={rev} id={t.id} />
                  <p className="mt-4 mb-1 text-xs font-semibold">회의별 흐름</p>
                  <Timeline key={`tl-${rev}`} id={t.id} />
                </div>
              </div>
            )}
          </td>
        </tr>
      )}
    </>
  );
}

function TasksView() {
  // ?overdue=1 / ?project=<id> (e.g. links from the dashboard) preset the filters
  const params = useSearchParams();
  const [f, setF] = useState<TaskFilters>(() => {
    const project = params.get("project");
    return { status: "OPEN", overdue: params.get("overdue") === "1" || undefined, project: project && /^([0-9a-f]{32}|none)$/.test(project) ? project : undefined };
  });
  const q = useDeferredValue(f.q ?? "");
  const key = JSON.stringify({ ...f, q });
  const { data, error, loading, setData } = useAsync(() => listTasks({ ...f, q }), [key]);
  const { data: people } = useAsync(() => listAssignees(f.project || undefined), [f.project]);
  const set = (patch: Partial<TaskFilters>) => setF((o) => ({ ...o, ...patch }));
  const overdue = data?.filter((t) => t.is_overdue).length ?? 0;
  return (
    <>
      <PageHeader title="업무" description="모든 프로젝트의 후속 업무를 담당자·마감일·상태로 관리합니다. 변경은 이력으로 남습니다." />
      <Card>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-[1fr_auto_auto_auto_auto_auto_auto]">
          <div className="relative sm:col-span-2 xl:col-span-1">
            <Icon name="search" className="absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input className="field pl-9" placeholder="업무, 담당자, 회의 제목 검색" value={f.q ?? ""} onChange={(e) => set({ q: e.target.value })} aria-label="업무 검색" />
          </div>
          <ProjectFilter value={f.project ?? ""} onChange={(project) => set({ project, assignee: "" })} className="field xl:w-44" />
          <select className="field xl:w-32" value={f.status} onChange={(e) => set({ status: e.target.value as TaskFilters["status"] })} aria-label="상태">
            <option value="OPEN">미완료 전체</option>
            <option value="ALL">모든 상태</option>
            {DISPLAY_STATUSES.map((s) => (
              <option key={s} value={s}>
                {DISPLAY_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <select className="field xl:w-32" value={f.assignee ?? ""} onChange={(e) => set({ assignee: e.target.value })} aria-label="담당자">
            <option value="">전체 담당자</option>
            {people?.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
          <input type="date" className="field xl:w-36" value={f.due_from ?? ""} onChange={(e) => set({ due_from: e.target.value })} aria-label="마감일 시작" />
          <input type="date" className="field xl:w-36" value={f.due_to ?? ""} onChange={(e) => set({ due_to: e.target.value })} aria-label="마감일 끝" />
          <label className="flex items-center gap-2 text-sm whitespace-nowrap">
            <input type="checkbox" checked={!!f.overdue} onChange={(e) => set({ overdue: e.target.checked })} /> 지연만
          </label>
        </div>
        {error && <Alert title="업무를 불러오지 못했습니다.">{error.message}</Alert>}
        {loading && !data && <Loading />}
        {data &&
          (data.length ? (
            <>
              <p className="muted mb-1 text-xs">
                {data.length}건{overdue > 0 && <span className="ml-2 text-red-600 dark:text-red-400">지연 {overdue}건</span>} · 마감일은 사용자가 정한 날짜, &lsquo;발언&rsquo;은 회의에서 말한 기한입니다.
              </p>
              <div className="-mx-5 overflow-x-auto">
                <table className="w-full min-w-[56rem] text-left text-sm">
                  <thead className="muted border-b border-slate-200 text-xs dark:border-slate-800">
                    <tr>
                      <th className="py-2 pr-3 pl-5 font-medium">업무</th>
                      <th className="py-2 pr-3 font-medium">담당자</th>
                      <th className="py-2 pr-3 font-medium">마감일</th>
                      <th className="py-2 pr-3 font-medium">우선순위</th>
                      <th className="py-2 pr-3 font-medium">상태</th>
                      <th className="py-2 pr-5" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {data.map((t) => (
                      <TaskRow key={t.id} t={t} onSaved={(nt) => setData(data.map((x) => (x.id === nt.id ? nt : x)))} />
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <EmptyState icon="tasks" title="조건에 맞는 업무가 없습니다." />
          ))}
      </Card>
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
