"use client";

import Link from "next/link";
import { type ReactNode, useMemo, useState } from "react";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Loading, cx } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { can } from "@/lib/si";
import {
  DELAY_SHORT,
  DELAY_TONE,
  DEP_LABEL,
  DEP_TYPES,
  WBS_STATUSES,
  WBS_STATUS_LABEL,
  addDays,
  dayDiff,
  depEnds,
  depPath,
  ganttRange,
  lagText,
  md,
  moveTarget,
  visibleItems,
  weekday,
  type MoveDir,
} from "@/lib/wbs";
import { listProjectActionItems } from "@/services/projects";
import { getAccess, listMembers, listPhases } from "@/services/si";
import {
  addDependency,
  createWbs,
  decideApproval,
  deleteDependency,
  deleteWbs,
  getWbs,
  linkTask,
  moveWbs,
  setBaseline,
  unlinkTask,
  updateWbs,
  wbsHistory,
  wbsTasks,
} from "@/services/wbs";
import type { Access, Member, Phase } from "@/types/si";
import type { DepType, WbsInput, WbsItem, WbsKind, WbsStatus, WbsView } from "@/types/wbs";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

// ---- summary + baseline ----------------------------------------------------------------------------------

function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: string; tone?: string }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
      <p className="muted text-[11px]">{label}</p>
      <p className={cx("text-lg font-semibold tabular-nums", tone)}>{value}</p>
      {sub && <p className="muted text-[11px] leading-snug">{sub}</p>}
    </div>
  );
}

function Summary({ v }: { v: WbsView }) {
  const s = v.summary;
  const late = s.overdue + s.behind + s.late_start;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
      <Stat label="전체 진행률 (가중)" value={s.progress === null ? "-" : `${s.progress}%`} sub={`작업 ${s.done}/${s.tasks} 완료 · 마일스톤 ${s.milestones}`} />
      <Stat label="지연 작업" value={late} tone={late ? "text-red-700 dark:text-red-400" : undefined} sub={`종료일 지남 ${s.overdue} · 진척 부족 ${s.behind} · 시작 지연 ${s.late_start}`} />
      <Stat label="선행 작업 영향" value={s.chain} tone={s.chain ? "text-orange-700 dark:text-orange-400" : undefined} sub="선행 작업 때문에 밀릴 작업" />
      <Stat label="계획 기간" value={<span className="text-sm">{md(s.planned_start)} ~ {md(s.planned_end)}</span>} sub={s.project_end ? `프로젝트 종료일 ${formatDate(s.project_end)}` : "프로젝트 종료일 미설정"} />
      <Stat
        label="예상 종료 (현재 진행 기준)"
        value={<span className="text-sm">{s.expected_end ? formatDate(s.expected_end) : "-"}</span>}
        tone={s.project_slip_days ? "text-red-700 dark:text-red-400" : undefined}
        sub={s.project_slip_days ? `프로젝트 종료일보다 ${s.project_slip_days}일 늦음` : "지연·선후행을 반영한 계산"}
      />
      <Stat
        label="다가오는 마일스톤 (14일)"
        value={s.upcoming_milestones.length}
        sub={s.upcoming_milestones.map((m) => `${md(m.date)} ${m.title}`).join(", ") || "없음"}
      />
    </div>
  );
}

function Baseline({ pid, v, perms, onChanged }: { pid: string; v: WbsView; perms: string[] | undefined; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const s = v.summary;
  const run = async (fn: () => Promise<string>) => {
    setBusy(true);
    setMsg(null);
    try {
      setMsg({ tone: "success", text: await fn() });
      onChanged();
    } catch (e) {
      setMsg({ tone: "error", text: errText(e) });
    } finally {
      setBusy(false);
    }
  };
  const canEdit = can(perms as never, "wbs.edit");
  const canDecide = can(perms as never, "wbs.baseline");
  // same rule as the server (_baseline_diff): leaves with planned dates that differ from their baseline
  const varied = v.items.filter(
    (i) => !i.is_summary && i.status !== "CANCELLED" && (i.planned_start || i.planned_end) && (i.baseline_start !== i.planned_start || i.baseline_end !== i.planned_end),
  ).length;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">기준 일정</span>
        {s.baseline_set ? (
          <span className="muted">확정됨{varied ? ` · 계획이 기준과 다른 작업 ${varied}건` : " · 계획과 같음"}</span>
        ) : (
          <span className="muted">아직 정하지 않음 — 처음 기준 일정은 PM이 현재 계획으로 확정합니다.</span>
        )}
        {canEdit && !s.pending_baseline && varied > 0 && (
          <Button
            variant="secondary"
            className="px-2.5 py-1 text-xs"
            loading={busy}
            disabled={!s.baseline_set && !canDecide}
            onClick={() =>
              void run(async () => {
                const r = await setBaseline(pid);
                return r.mode === "SET" ? `기준 일정을 확정했습니다 (${r.count}건).` : `기준 일정 변경 승인을 요청했습니다 (${r.count}건). PM이 승인하면 반영됩니다.`;
              })
            }
          >
            {s.baseline_set ? "기준 일정 변경 요청" : "현재 계획으로 기준 일정 확정"}
          </Button>
        )}
      </div>
      {s.pending_baseline && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm dark:border-amber-500/40 dark:bg-amber-500/10">
          <span>
            승인 대기: <b>{s.pending_baseline.title}</b> · {s.pending_baseline.requested_by} 요청 · {formatDateTime(s.pending_baseline.created_at)}
          </span>
          {canDecide ? (
            <span className="ml-auto flex gap-2">
              <Button className="px-2.5 py-1 text-xs" loading={busy} onClick={() => void run(async () => (await decideApproval(s.pending_baseline!.id, true), "기준 일정 변경을 승인해 반영했습니다."))}>
                승인
              </Button>
              <Button variant="secondary" className="px-2.5 py-1 text-xs" loading={busy} onClick={() => void run(async () => (await decideApproval(s.pending_baseline!.id, false), "요청을 거절했습니다. 기준 일정은 그대로입니다."))}>
                거절
              </Button>
            </span>
          ) : (
            <span className="muted ml-auto text-xs">PM이 승인하면 기준 일정에 반영됩니다.</span>
          )}
        </div>
      )}
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}
    </div>
  );
}

// ---- table -----------------------------------------------------------------------------------------------

function DelayBadge({ it }: { it: WbsItem }) {
  if (!it.delay) return null;
  return (
    <Badge className={DELAY_TONE[it.delay.kind]}>
      <span title={it.delay.label}>{DELAY_SHORT[it.delay.kind]}</span>
    </Badge>
  );
}

function ProgressCell({ it }: { it: WbsItem }) {
  if (it.kind === "MILESTONE") return <span className="muted text-xs">{it.status === "DONE" ? "달성" : "-"}</span>;
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1.5 w-14 rounded-full bg-slate-200 dark:bg-slate-700">
        <div className={cx("h-1.5 rounded-full", it.delay?.kind === "OVERDUE" ? "bg-red-500" : "bg-indigo-500")} style={{ width: `${Math.min(100, it.progress)}%` }} />
      </div>
      <span className="text-xs tabular-nums">{Math.round(it.progress)}%</span>
    </div>
  );
}

const MOVES: { dir: MoveDir; glyph: string; label: string }[] = [
  { dir: "up", glyph: "↑", label: "위로" },
  { dir: "down", glyph: "↓", label: "아래로" },
  { dir: "outdent", glyph: "⇤", label: "상위 단계로 (내어쓰기)" },
  { dir: "indent", glyph: "⇥", label: "위 작업의 하위로 (들여쓰기)" },
];

function WbsTable({
  all,
  rows,
  collapsed,
  toggle,
  canEdit,
  busy,
  onOpen,
  onAddChild,
  onMove,
  onDelete,
}: {
  all: WbsItem[];
  rows: WbsItem[];
  collapsed: Set<string>;
  toggle: (id: string) => void;
  canEdit: boolean;
  busy: boolean;
  onOpen: (it: WbsItem) => void;
  onAddChild: (it: WbsItem) => void;
  onMove: (it: WbsItem, dir: MoveDir) => void;
  onDelete: (it: WbsItem) => void;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[60rem] text-sm">
        <thead>
          <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
            <th className="py-1.5 pr-2 font-medium">WBS</th>
            <th className="py-1.5 pr-2 font-medium">작업</th>
            <th className="py-1.5 pr-2 font-medium">담당</th>
            <th className="py-1.5 pr-2 font-medium">계획</th>
            <th className="py-1.5 pr-2 font-medium">진행률</th>
            <th className="py-1.5 pr-2 font-medium">상태</th>
            <th className="py-1.5 pr-2 font-medium">지연</th>
            {canEdit && <th className="py-1.5 font-medium">편집</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((it) => (
            <tr key={it.id} className={cx("border-b border-slate-100 align-middle dark:border-slate-800", it.is_summary && "bg-slate-50/70 font-medium dark:bg-slate-800/40")}>
              <td className="py-1.5 pr-2 font-mono text-xs whitespace-nowrap">{it.code}</td>
              <td className="py-1.5 pr-2">
                <div className="flex min-w-48 items-center gap-1" style={{ paddingLeft: `${it.depth * 16}px` }}>
                  {it.is_summary ? (
                    <button type="button" className="muted w-4 text-xs" aria-label={collapsed.has(it.id) ? `${it.title} 펼치기` : `${it.title} 접기`} onClick={() => toggle(it.id)}>
                      {collapsed.has(it.id) ? "▸" : "▾"}
                    </button>
                  ) : (
                    <span className="w-4 text-center text-xs text-indigo-500">{it.kind === "MILESTONE" ? "◆" : ""}</span>
                  )}
                  <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => onOpen(it)}>
                    {it.title}
                  </button>
                  {it.task_count > 0 && <span className="muted text-[11px]">· 회의 업무 {it.task_count}</span>}
                </div>
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{it.assignee ?? <span className="muted">-</span>}</td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap tabular-nums">
                {it.kind === "MILESTONE" ? md(it.planned_end) : `${md(it.planned_start)} ~ ${md(it.planned_end)}`}
                {it.planned_days && it.kind !== "MILESTONE" ? <span className="muted"> ({it.planned_days}일)</span> : null}
                {it.baseline_variance_days ? (
                  <span className={cx("ml-1", it.baseline_variance_days > 0 ? "text-red-600 dark:text-red-400" : "text-emerald-600")}>
                    기준 {it.baseline_variance_days > 0 ? "+" : ""}
                    {it.baseline_variance_days}일
                  </span>
                ) : null}
              </td>
              <td className="py-1.5 pr-2">
                <ProgressCell it={it} />
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{it.status_label}</td>
              <td className="py-1.5 pr-2">
                <DelayBadge it={it} />
              </td>
              {canEdit && (
                <td className="py-1 whitespace-nowrap">
                  {MOVES.map((m) => (
                    <button
                      key={m.dir}
                      type="button"
                      className="muted rounded px-1 text-sm hover:bg-slate-100 disabled:opacity-30 dark:hover:bg-slate-800"
                      aria-label={`${it.title} ${m.label}`}
                      title={m.label}
                      disabled={busy || !moveTarget(all, it, m.dir)}
                      onClick={() => onMove(it, m.dir)}
                    >
                      {m.glyph}
                    </button>
                  ))}
                  {it.kind === "TASK" && (
                    <button type="button" className="muted rounded px-1 text-sm hover:bg-slate-100 dark:hover:bg-slate-800" title="하위 작업 추가" aria-label={`${it.title} 하위 작업 추가`} onClick={() => onAddChild(it)} disabled={busy}>
                      ＋
                    </button>
                  )}
                  <button type="button" className="muted rounded px-1 text-sm hover:bg-slate-100 dark:hover:bg-slate-800" title="삭제" aria-label={`${it.title} 삭제`} onClick={() => onDelete(it)} disabled={busy}>
                    ✕
                  </button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---- Gantt (SVG) ------------------------------------------------------------------------------------------

const ROW = 28;
const HEAD = 34;
const LABEL = 220;

function Gantt({ rows, deps, today, scale, onOpen }: { rows: WbsItem[]; deps: WbsView["dependencies"]; today: string; scale: "day" | "week"; onOpen: (it: WbsItem) => void }) {
  const range = ganttRange(rows, today);
  if (!range) return <p className="muted py-6 text-center text-sm">계획 일정이 있는 작업이 없습니다. 작업에 계획 시작·종료일을 넣으면 간트 차트가 그려집니다.</p>;
  const ppd = scale === "day" ? 22 : 7;
  const W = LABEL + range.days * ppd;
  const H = HEAD + rows.length * ROW + 6;
  const x = (d: string) => LABEL + dayDiff(range.start, d) * ppd;
  const xe = (d: string) => x(d) + ppd;
  const rowOf = new Map(rows.map((r, i) => [r.id, i]));
  const days = Array.from({ length: range.days }, (_, i) => addDays(range.start, i));
  const yMid = (i: number) => HEAD + i * ROW + ROW / 2;
  const monthRoom = (d: string) => dayDiff(d, `${addDays(`${d.slice(0, 7)}-01`, 32).slice(0, 7)}-01`); // days until the next month starts
  const ends = (it: WbsItem, which: "start" | "end") => {
    if (it.kind === "MILESTONE" && it.planned_end) return x(it.planned_end) + ppd / 2;
    const d = which === "start" ? it.planned_start : it.planned_end;
    return d ? (which === "start" ? x(d) : xe(d)) : null;
  };
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-700">
      <svg width={W} height={H} role="img" aria-label="간트 차트" className="block text-slate-700 dark:text-slate-200">
        <defs>
          <marker id="wbs-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
            <path d="M0,0 L8,4 L0,8 z" className="fill-slate-500 dark:fill-slate-400" />
          </marker>
          <pattern id="wbs-slip" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="3" height="6" className="fill-red-400/70" />
          </pattern>
        </defs>
        {/* weekends + month / day header */}
        {days.map((d) => {
          const wd = weekday(d);
          // the range start gets a month label only when the next month's label is far enough away
          const first = d.endsWith("-01") || (d === range.start && monthRoom(d) * ppd >= 90);
          return (
            <g key={d}>
              {scale === "day" && wd >= 5 && <rect x={x(d)} y={HEAD} width={ppd} height={H - HEAD} className="fill-slate-100 dark:fill-slate-800/60" />}
              {scale === "week" && wd === 0 && <line x1={x(d)} x2={x(d)} y1={HEAD - 12} y2={H} className="stroke-slate-200 dark:stroke-slate-700" />}
              {first && (
                <text x={x(d) + 2} y={12} className="fill-current text-[10px] font-semibold">
                  {+d.slice(0, 4)}년 {+d.slice(5, 7)}월
                </text>
              )}
              {scale === "day" ? (
                <text x={x(d) + ppd / 2} y={HEAD - 6} textAnchor="middle" className={cx("text-[9px]", wd >= 5 ? "fill-slate-400" : "fill-current")}>
                  {+d.slice(8, 10)}
                </text>
              ) : (
                wd === 0 && (
                  <text x={x(d) + 2} y={HEAD - 6} className="fill-current text-[9px]">
                    {md(d)}
                  </text>
                )
              )}
            </g>
          );
        })}
        <line x1={0} x2={W} y1={HEAD} y2={HEAD} className="stroke-slate-300 dark:stroke-slate-600" />
        {rows.map((it, i) => {
          const y = HEAD + i * ROW;
          const late = it.delay && it.delay.kind !== "CHILD";
          return (
            <g key={it.id} className="cursor-pointer" onClick={() => onOpen(it)}>
              <title>{`${it.code} ${it.title}${it.delay ? ` — ${it.delay.label}` : ""}`}</title>
              <rect x={0} y={y} width={W} height={ROW} className="fill-transparent hover:fill-indigo-50/60 dark:hover:fill-indigo-500/10" />
              <line x1={0} x2={W} y1={y + ROW} y2={y + ROW} className="stroke-slate-100 dark:stroke-slate-800" />
              <text x={6 + it.depth * 10} y={y + ROW / 2 + 4} className={cx("fill-current text-[11px]", it.is_summary && "font-semibold")}>
                <tspan className="fill-slate-400 font-mono">{it.code}</tspan> {it.title.length > 22 - it.depth ? `${it.title.slice(0, 21 - it.depth)}…` : it.title}
              </text>
              {it.baseline_start && it.baseline_end && it.kind !== "MILESTONE" && (
                <rect x={x(it.baseline_start)} y={y + ROW - 7} width={xe(it.baseline_end) - x(it.baseline_start)} height={3} rx={1} className="fill-slate-400/70" />
              )}
              {it.kind === "MILESTONE" && it.planned_end ? (
                <path
                  d={`M${x(it.planned_end) + ppd / 2},${y + 6} l7,8 l-7,8 l-7,-8 z`}
                  className={cx(it.status === "DONE" ? "fill-emerald-500" : late ? "fill-red-500" : "fill-indigo-600 dark:fill-indigo-400")}
                />
              ) : it.planned_start && it.planned_end ? (
                it.is_summary ? (
                  <g className="fill-slate-700 dark:fill-slate-300">
                    <rect x={x(it.planned_start)} y={y + 9} width={xe(it.planned_end) - x(it.planned_start)} height={6} />
                    <path d={`M${x(it.planned_start)},${y + 15} l0,5 l5,-5 z M${xe(it.planned_end)},${y + 15} l0,5 l-5,-5 z`} />
                  </g>
                ) : (
                  <g>
                    <rect
                      x={x(it.planned_start)}
                      y={y + 6}
                      width={xe(it.planned_end) - x(it.planned_start)}
                      height={ROW - 14}
                      rx={3}
                      className={cx(it.status === "CANCELLED" ? "fill-slate-200 dark:fill-slate-700" : late ? "fill-red-200 dark:fill-red-500/30" : "fill-indigo-200 dark:fill-indigo-500/30")}
                    />
                    <rect
                      x={x(it.planned_start)}
                      y={y + 6}
                      width={((xe(it.planned_end) - x(it.planned_start)) * Math.min(100, it.progress)) / 100}
                      height={ROW - 14}
                      rx={3}
                      className={cx(late ? "fill-red-500" : it.status === "DONE" ? "fill-emerald-500" : "fill-indigo-500")}
                    />
                  </g>
                )
              ) : null}
              {!it.is_summary && it.kind !== "MILESTONE" && it.planned_end && it.expected_end && it.expected_end > it.planned_end && (
                <rect x={xe(it.planned_end)} y={y + 6} width={xe(it.expected_end) - xe(it.planned_end)} height={ROW - 14} rx={2} fill="url(#wbs-slip)" />
              )}
            </g>
          );
        })}
        {deps.map((d) => {
          const pi = rowOf.get(d.predecessor_id);
          const si = rowOf.get(d.successor_id);
          if (pi === undefined || si === undefined) return null;
          const e = depEnds(d.type);
          const x1 = ends(rows[pi], e.from);
          const x2 = ends(rows[si], e.to);
          if (x1 === null || x2 === null) return null;
          return <path key={d.id} d={depPath(x1, yMid(pi), x2, yMid(si))} className="fill-none stroke-slate-500 dark:stroke-slate-400" strokeWidth={1.2} markerEnd="url(#wbs-arrow)" />;
        })}
        {dayDiff(range.start, today) >= 0 && (
          <g>
            <line x1={x(today) + ppd / 2} x2={x(today) + ppd / 2} y1={HEAD - 4} y2={H} className="stroke-red-500" strokeWidth={1.5} strokeDasharray="4 3" />
            <text x={x(today) + ppd / 2 + 3} y={HEAD - 20} className="fill-red-600 text-[9px] font-semibold">
              오늘
            </text>
          </g>
        )}
        <line x1={LABEL - 1} x2={LABEL - 1} y1={0} y2={H} className="stroke-slate-300 dark:stroke-slate-600" />
      </svg>
    </div>
  );
}

// ---- item dialog -----------------------------------------------------------------------------------------

interface Form {
  title: string;
  kind: WbsKind;
  assignee: string; // user id | "__name" | ""
  assignee_name: string;
  phase_id: string;
  planned_start: string;
  planned_end: string;
  actual_start: string;
  actual_end: string;
  progress: number;
  status: WbsStatus;
  weight: string;
  description: string;
}

const toForm = (it: WbsItem | null): Form => ({
  title: it?.title ?? "",
  kind: it?.kind ?? "TASK",
  assignee: it?.assignee_user_id ?? (it?.assignee_name ? "__name" : ""),
  assignee_name: it?.assignee_name ?? "",
  phase_id: it?.phase_id ?? "",
  planned_start: it?.planned_start ?? "",
  planned_end: it?.planned_end ?? "",
  actual_start: it?.actual_start ?? "",
  actual_end: it?.actual_end ?? "",
  progress: Math.round(it?.progress ?? 0),
  status: it?.status ?? "NOT_STARTED",
  weight: it?.weight ? String(it.weight) : "",
  description: it?.description ?? "",
});

function toInput(f: Form, selfOnly: boolean, summary: boolean): WbsInput {
  const n = (s: string) => s || null;
  const own: WbsInput = summary ? {} : { progress: f.progress, status: f.status, actual_start: n(f.actual_start), actual_end: n(f.actual_end) };
  if (selfOnly) return own;
  return {
    ...own,
    title: f.title.trim(),
    kind: f.kind,
    assignee_user_id: f.assignee && f.assignee !== "__name" ? f.assignee : null,
    assignee_name: f.assignee === "__name" ? n(f.assignee_name.trim()) : null,
    phase_id: n(f.phase_id),
    ...(summary ? {} : f.kind === "MILESTONE" ? { planned_end: n(f.planned_end) } : { planned_start: n(f.planned_start), planned_end: n(f.planned_end) }),
    weight: f.weight ? Number(f.weight) : null,
    description: n(f.description.trim()),
  };
}

/** Only what changed (PATCH). */
function changed(before: WbsInput, after: WbsInput): WbsInput {
  return Object.fromEntries(Object.entries(after).filter(([k, v]) => (before as Record<string, unknown>)[k] !== v)) as WbsInput;
}

const HIST_FIELD: Record<string, string> = {
  title: "이름", kind: "종류", status: "상태", progress: "진행률", planned_start: "계획 시작", planned_end: "계획 종료", actual_start: "실적 시작",
  actual_end: "실적 종료", baseline_start: "기준 시작", baseline_end: "기준 종료", assignee_user_id: "담당자", assignee_name: "담당자(이름)",
  phase_id: "단계", weight: "가중치", description: "설명", predecessor: "선행 작업", parent_id: "상위 항목", deleted_at: "삭제",
};
const SOURCE_LABEL: Record<string, string> = { USER: "", APPROVAL: "승인 반영", BASELINE: "기준 확정", SYSTEM: "시스템" };

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-800">
      <h4 className="text-sm font-semibold">{title}</h4>
      {children}
    </div>
  );
}

function ItemDialog({
  pid,
  item,
  parent,
  all,
  members,
  phases,
  access,
  onClose,
  onSaved,
}: {
  pid: string;
  item: WbsItem | null;
  parent: WbsItem | null;
  all: WbsItem[];
  members: Member[];
  phases: Phase[];
  access: Access;
  onClose: () => void;
  onSaved: () => void;
}) {
  const perms = access.permissions;
  const canEdit = can(perms, "wbs.edit");
  const selfOnly = !canEdit && !!item && item.assignee_user_id === access.user_id && can(perms, "wbs.progress");
  const readOnly = !canEdit && !selfOnly;
  const summary = !!item?.is_summary;
  const [f, setF] = useState<Form>(() => toForm(item));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dep, setDep] = useState<{ pred: string; type: DepType; lag: number }>({ pred: "", type: "FS", lag: 0 });
  const [taskPick, setTaskPick] = useState("");
  const [tick, setTick] = useState(0);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((o) => ({ ...o, [k]: v }));
  const tasks = useAsync(() => (item && !summary ? wbsTasks(item.id) : Promise.resolve([])), [item?.id, tick]);
  const projTasks = useAsync(() => (item && !summary && canEdit ? listProjectActionItems(pid) : Promise.resolve([])), [pid, item?.id, canEdit]);
  const hist = useAsync(() => (item ? wbsHistory(item.id) : Promise.resolve([])), [item?.id, tick]);
  const leafOptions = all.filter((x) => !x.is_summary && x.id !== item?.id && !item?.predecessors.some((p) => p.item_id === x.id));
  const names = Object.fromEntries(members.map((m) => [m.user_id, m.display_name ?? m.username ?? ""]));
  const phaseNames = Object.fromEntries(phases.map((p) => [p.id, p.name]));
  const showVal = (field: string, v: string | null) =>
    v === null ? "없음" : field === "status" ? (WBS_STATUS_LABEL[v as WbsStatus] ?? v) : field === "assignee_user_id" ? (names[v] ?? v) : field === "phase_id" ? (phaseNames[v] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v;

  const act = async (fn: () => Promise<unknown>, close = false) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setTick((n) => n + 1);
      onSaved();
      if (close) onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const save = () => {
    if (!selfOnly && !f.title.trim()) return setError("작업 이름을 입력하세요.");
    const after = toInput(f, selfOnly, summary);
    if (!item) return void act(() => createWbs(pid, { ...(after as WbsInput & { title: string }), parent_id: parent?.id ?? null }), true);
    const body = changed(toInput(toForm(item), selfOnly, summary), after);
    if (!Object.keys(body).length) return onClose();
    void act(() => updateWbs(item.id, body), true);
  };
  const disabled = readOnly || busy;
  const inputDate = (k: "planned_start" | "planned_end" | "actual_start" | "actual_end", label: string, off: boolean) => (
    <label className="text-xs">
      <span className="muted mb-1 block">{label}</span>
      <input type="date" className="field py-1.5 text-sm" value={f[k]} disabled={disabled || off} onChange={(e) => set(k, e.target.value)} />
    </label>
  );
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={item ? `${item.code} ${item.title}` : parent ? `‘${parent.title}’ 하위 작업 추가` : "작업 추가"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            {readOnly ? "닫기" : "취소"}
          </Button>
          {!readOnly && (
            <Button onClick={save} loading={busy}>
              저장
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-4">
        {error && <Alert>{error}</Alert>}
        {selfOnly && <Alert tone="info">담당 작업이라 진행률·상태·실적 일자만 바꿀 수 있습니다.</Alert>}
        {summary && <p className="muted text-xs">하위 작업이 있는 요약 작업입니다. 일정·진행률·상태는 하위 작업에서 계산됩니다.</p>}
        {item?.delay && <Alert tone="warning">{item.delay.label}</Alert>}
        <div className="grid gap-3 sm:grid-cols-[1fr_9rem]">
          <label className="text-xs">
            <span className="muted mb-1 block">작업 이름</span>
            <input className="field py-1.5 text-sm" maxLength={300} value={f.title} disabled={disabled || selfOnly} onChange={(e) => set("title", e.target.value)} />
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">종류</span>
            <select className="field py-1.5 text-sm" value={f.kind} disabled={disabled || selfOnly || summary} onChange={(e) => set("kind", e.target.value as WbsKind)}>
              <option value="TASK">작업</option>
              <option value="MILESTONE">마일스톤</option>
            </select>
          </label>
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-xs">
            <span className="muted mb-1 block">담당자</span>
            <select className="field py-1.5 text-sm" value={f.assignee} disabled={disabled || selfOnly} onChange={(e) => set("assignee", e.target.value)}>
              <option value="">미지정</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.display_name ?? m.username}
                </option>
              ))}
              <option value="__name">구성원 아님 (이름 입력)</option>
            </select>
          </label>
          {f.assignee === "__name" ? (
            <label className="text-xs">
              <span className="muted mb-1 block">담당자 이름</span>
              <input className="field py-1.5 text-sm" maxLength={200} value={f.assignee_name} disabled={disabled || selfOnly} onChange={(e) => set("assignee_name", e.target.value)} />
            </label>
          ) : (
            <span className="hidden sm:block" />
          )}
          <label className="text-xs">
            <span className="muted mb-1 block">프로젝트 단계</span>
            <select className="field py-1.5 text-sm" value={f.phase_id} disabled={disabled || selfOnly} onChange={(e) => set("phase_id", e.target.value)}>
              <option value="">-</option>
              {phases.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {f.kind === "MILESTONE" ? (
            <label className="col-span-2 text-xs">
              <span className="muted mb-1 block">마일스톤 일자</span>
              <input type="date" className="field py-1.5 text-sm" value={f.planned_end} disabled={disabled || selfOnly} onChange={(e) => set("planned_end", e.target.value)} />
            </label>
          ) : (
            <>
              {inputDate("planned_start", "계획 시작", selfOnly || summary)}
              {inputDate("planned_end", "계획 종료", selfOnly || summary)}
            </>
          )}
          {inputDate("actual_start", "실적 시작", summary)}
          {inputDate("actual_end", "실적 종료", summary)}
        </div>
        {item?.baseline_end && (
          <p className="muted text-xs">
            기준 일정: {item.baseline_start ? formatDate(item.baseline_start) : "-"} ~ {formatDate(item.baseline_end)} (기준 일정은 ‘기준 일정 변경 요청’ → PM 승인으로만 바뀝니다)
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-xs">
            <span className="muted mb-1 block">진행률 {f.progress}%</span>
            <input type="range" min={0} max={100} step={5} className="w-full" value={f.progress} disabled={disabled || summary || f.kind === "MILESTONE"} onChange={(e) => set("progress", +e.target.value)} />
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">상태</span>
            <select className="field py-1.5 text-sm" value={f.status} disabled={disabled || summary} onChange={(e) => set("status", e.target.value as WbsStatus)}>
              {WBS_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {WBS_STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">가중치 (비우면 계획 일수)</span>
            <input type="number" min={0} step="any" className="field py-1.5 text-sm" value={f.weight} disabled={disabled || selfOnly || summary} onChange={(e) => set("weight", e.target.value)} />
          </label>
        </div>
        <label className="block text-xs">
          <span className="muted mb-1 block">설명</span>
          <textarea className="field min-h-14 text-sm" maxLength={5000} value={f.description} disabled={disabled || selfOnly} onChange={(e) => set("description", e.target.value)} />
        </label>

        {item && !summary && (
          <Section title="선후행">
            {item.predecessors.length === 0 && item.successors.length === 0 && <p className="muted text-xs">선후행 관계가 없습니다.</p>}
            <ul className="space-y-1 text-xs">
              {item.predecessors.map((p) => (
                <li key={p.id} className="flex items-center gap-2">
                  <span className="muted">선행</span> <span className="font-mono">{p.code}</span> {p.title} · {DEP_LABEL[p.type]}
                  {lagText(p.lag_days)}
                  {canEdit && (
                    <button type="button" className="muted ml-auto hover:text-red-600" aria-label={`선행 ${p.title} 삭제`} disabled={busy} onClick={() => void act(() => deleteDependency(p.id))}>
                      ✕
                    </button>
                  )}
                </li>
              ))}
              {item.successors.map((s) => (
                <li key={s.id}>
                  <span className="muted">후행</span> <span className="font-mono">{s.code}</span> {s.title} · {s.type}
                  {lagText(s.lag_days)}
                </li>
              ))}
            </ul>
            {canEdit && (
              <div className="flex flex-wrap items-end gap-2">
                <select className="field w-56 py-1 text-xs" aria-label="선행 작업" value={dep.pred} onChange={(e) => setDep({ ...dep, pred: e.target.value })}>
                  <option value="">선행 작업 선택</option>
                  {leafOptions.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.code} {x.title}
                    </option>
                  ))}
                </select>
                <select className="field w-40 py-1 text-xs" aria-label="관계 종류" value={dep.type} onChange={(e) => setDep({ ...dep, type: e.target.value as DepType })}>
                  {DEP_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {DEP_LABEL[t]}
                    </option>
                  ))}
                </select>
                <label className="text-xs">
                  <span className="muted">지연(일)</span>
                  <input type="number" className="field ml-1 inline w-16 py-1 text-xs" value={dep.lag} onChange={(e) => setDep({ ...dep, lag: +e.target.value })} />
                </label>
                <Button
                  variant="secondary"
                  className="px-2 py-1 text-xs"
                  disabled={!dep.pred || busy}
                  onClick={() => void act(() => addDependency(pid, { predecessor_id: dep.pred, successor_id: item.id, type: dep.type, lag_days: dep.lag })).then(() => setDep({ pred: "", type: "FS", lag: 0 }))}
                >
                  선행 추가
                </Button>
              </div>
            )}
          </Section>
        )}

        {item && !summary && (
          <Section title="관련 회의 업무">
            {tasks.data && tasks.data.length === 0 && <p className="muted text-xs">연결된 회의 업무가 없습니다. 회의에서 나온 업무를 이 작업에 연결하면 여기서 함께 봅니다 (진행률은 자동으로 바뀌지 않음).</p>}
            <ul className="space-y-1 text-xs">
              {tasks.data?.map((t) => (
                <li key={t.id} className="flex items-center gap-2">
                  <Link href={`/meetings/${t.meeting_id}`} className="muted hover:text-indigo-600">
                    {formatDate(t.meeting_date)} {t.meeting_title}
                  </Link>
                  <span className="min-w-0 flex-1 truncate">
                    {t.task} · {t.assignee}
                  </span>
                  {canEdit && (
                    <button type="button" className="muted hover:text-red-600" aria-label={`${t.task} 연결 해제`} disabled={busy} onClick={() => void act(() => unlinkTask(item.id, t.id))}>
                      ✕
                    </button>
                  )}
                </li>
              ))}
            </ul>
            {canEdit && (
              <div className="flex gap-2">
                <select className="field py-1 text-xs" aria-label="연결할 회의 업무" value={taskPick} onChange={(e) => setTaskPick(e.target.value)}>
                  <option value="">회의 업무 선택</option>
                  {(projTasks.data ?? [])
                    .filter((t) => !tasks.data?.some((x) => x.id === t.id))
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {formatDate(t.meeting_date)} · {t.task} ({t.assignee})
                      </option>
                    ))}
                </select>
                <Button variant="secondary" className="px-2 py-1 text-xs" disabled={!taskPick || busy} onClick={() => void act(() => linkTask(item.id, taskPick)).then(() => setTaskPick(""))}>
                  연결
                </Button>
              </div>
            )}
          </Section>
        )}

        {item && (
          <Section title="변경 이력">
            {hist.data && hist.data.length === 0 && <p className="muted text-xs">변경 이력이 없습니다.</p>}
            <ul className="max-h-40 space-y-1 overflow-y-auto text-xs">
              {hist.data?.map((h) => (
                <li key={h.id} className="flex flex-wrap gap-x-2">
                  <span className="muted w-28 shrink-0 tabular-nums">{formatDateTime(h.at)}</span>
                  <span className="min-w-0 flex-1">
                    {HIST_FIELD[h.field] ?? h.field}: {h.old_value === null && h.field === "title" ? `생성 (${h.new_value})` : `${showVal(h.field, h.old_value)} → ${showVal(h.field, h.new_value)}`}
                    {SOURCE_LABEL[h.source] ? <span className="muted"> · {SOURCE_LABEL[h.source]}</span> : null}
                  </span>
                  <span className="muted">{h.changed_by}</span>
                </li>
              ))}
            </ul>
          </Section>
        )}
      </div>
    </Modal>
  );
}

// ---- tab ---------------------------------------------------------------------------------------------------

export function ProjectWbsTab({ projectId }: { projectId: string }) {
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const { data, error, loading, reload } = useAsync(() => getWbs(projectId), [projectId]);
  const members = useAsync(() => listMembers(projectId), [projectId]);
  const phases = useAsync(() => listPhases(projectId), [projectId]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [scale, setScale] = useState<"day" | "week">("day");
  const [dialog, setDialog] = useState<{ item: WbsItem | null; parent: WbsItem | null } | null>(null);
  const [deleting, setDeleting] = useState<WbsItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [actError, setActError] = useState<string | null>(null);
  const rows = useMemo(() => (data ? visibleItems(data.items, collapsed) : []), [data, collapsed]);
  const perms = access.data?.permissions;
  const canEdit = can(perms, "wbs.edit");

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setActError(null);
    try {
      await fn();
      reload();
    } catch (e) {
      setActError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (id: string) =>
    setCollapsed((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  if (error || access.error) return <Alert title="WBS를 불러오지 못했습니다">{(error ?? access.error)?.message}</Alert>;
  if ((loading && !data) || !access.data) return <Loading />;
  if (!data) return null;
  const item = dialog?.item ? data.items.find((x) => x.id === dialog.item!.id) ?? dialog.item : null; // fresh copy after a reload
  return (
    <div className="space-y-4">
      <Card>
        <div className="space-y-4">
          <Summary v={data} />
          <Baseline pid={projectId} v={data} perms={perms} onChanged={reload} />
        </div>
      </Card>
      <Card
        title="WBS"
        action={
          canEdit ? (
            <Button icon="plus" className="px-3 py-1.5" onClick={() => setDialog({ item: null, parent: null })}>
              작업 추가
            </Button>
          ) : (
            <span className="muted text-xs">담당 작업은 이름을 눌러 진행률을 갱신할 수 있습니다</span>
          )
        }
      >
        {actError && <Alert>{actError}</Alert>}
        {data.items.length === 0 ? (
          <EmptyState icon="tasks" title="WBS가 없습니다" description={canEdit ? "‘작업 추가’로 최상위 작업(예: 분석·설계·개발)을 만들고, 그 아래에 세부 작업을 추가하세요." : "PM·PL이 WBS를 만들면 여기에 표시됩니다."} />
        ) : (
          <WbsTable
            all={data.items}
            rows={rows}
            collapsed={collapsed}
            toggle={toggle}
            canEdit={canEdit}
            busy={busy}
            onOpen={(it) => setDialog({ item: it, parent: null })}
            onAddChild={(it) => setDialog({ item: null, parent: it })}
            onMove={(it, dir) => {
              const t = moveTarget(data.items, it, dir);
              if (t) void run(() => moveWbs(it.id, t.parent_id, t.position));
            }}
            onDelete={setDeleting}
          />
        )}
      </Card>
      {data.items.length > 0 && (
        <Card
          title="간트 차트"
          action={
            <div className="flex items-center gap-1 text-xs" role="group" aria-label="간트 눈금">
              {(["day", "week"] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  className={cx("rounded px-2 py-1", scale === s ? "bg-indigo-600 text-white" : "muted hover:bg-slate-100 dark:hover:bg-slate-800")}
                  onClick={() => setScale(s)}
                  aria-pressed={scale === s}
                >
                  {s === "day" ? "일" : "주"}
                </button>
              ))}
            </div>
          }
        >
          <Gantt rows={rows} deps={data.dependencies} today={data.today} scale={scale} onOpen={(it) => setDialog({ item: it, parent: null })} />
          <p className="muted mt-2 text-xs">
            막대 = 계획, 진한 부분 = 진행률, 아래 회색 선 = 기준 일정, 빗금 = 지연·선후행으로 예상되는 연장, ◆ = 마일스톤, 화살표 = 선후행, 빨간 점선 = 오늘 ({formatDate(data.today)}).
          </p>
        </Card>
      )}
      {dialog && (
        <ItemDialog
          pid={projectId}
          item={item}
          parent={dialog.parent}
          all={data.items}
          members={members.data ?? []}
          phases={phases.data?.phases ?? []}
          access={access.data}
          onClose={() => setDialog(null)}
          onSaved={reload}
        />
      )}
      <ConfirmDialog
        open={!!deleting}
        title="작업 삭제"
        confirmLabel="삭제"
        tone="danger"
        loading={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && void run(() => deleteWbs(deleting.id)).then(() => setDeleting(null))}
      >
        <p className="text-sm">
          <b>
            {deleting?.code} {deleting?.title}
          </b>
          을(를) WBS에서 뺍니다. 걸려 있는 선후행은 함께 해제되고, 연결된 회의 업무는 연결만 풀립니다 (회의 업무 자체는 그대로). 변경 이력에는 남습니다.
        </p>
      </ConfirmDialog>
    </div>
  );
}
