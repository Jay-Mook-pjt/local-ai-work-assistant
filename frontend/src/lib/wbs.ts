import type { DelayKind, DepType, WbsItem, WbsStatus } from "@/types/wbs";

export const WBS_STATUSES: WbsStatus[] = ["NOT_STARTED", "IN_PROGRESS", "DONE", "ON_HOLD", "CANCELLED"];
export const WBS_STATUS_LABEL: Record<WbsStatus, string> = { NOT_STARTED: "시작 전", IN_PROGRESS: "진행 중", DONE: "완료", ON_HOLD: "보류", CANCELLED: "취소" };
export const DEP_TYPES: DepType[] = ["FS", "SS", "FF", "SF"];
export const DEP_LABEL: Record<DepType, string> = { FS: "끝나면 시작 (FS)", SS: "같이 시작 (SS)", FF: "같이 끝남 (FF)", SF: "시작하면 끝남 (SF)" };
export const DELAY_TONE: Record<DelayKind, string> = {
  OVERDUE: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  BEHIND: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  LATE_START: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  CHAIN: "bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300",
  CHILD: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};
export const DELAY_SHORT: Record<DelayKind, string> = { OVERDUE: "지연", BEHIND: "진척 부족", LATE_START: "시작 지연", CHAIN: "선행 영향", CHILD: "하위 지연" };

const DAY = 86_400_000;
const parse = (iso: string) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
/** Whole days from a to b (ISO dates, b − a). */
export const dayDiff = (a: string, b: string) => Math.round((parse(b) - parse(a)) / DAY);
export function addDays(iso: string, n: number): string {
  return new Date(parse(iso) + n * DAY).toISOString().slice(0, 10);
}
/** 0 = Monday … 6 = Sunday */
export const weekday = (iso: string) => (new Date(parse(iso)).getUTCDay() + 6) % 7;

/** Items still shown when some summaries are collapsed (items come in tree order). */
export function visibleItems(items: WbsItem[], collapsed: ReadonlySet<string>): WbsItem[] {
  const hidden = new Set<string>();
  return items.filter((it) => {
    if (it.parent_id && (hidden.has(it.parent_id) || collapsed.has(it.parent_id))) {
      hidden.add(it.id);
      return false;
    }
    return true;
  });
}

export function siblings(items: WbsItem[], it: Pick<WbsItem, "parent_id">): WbsItem[] {
  return items.filter((x) => x.parent_id === it.parent_id);
}

export type MoveDir = "up" | "down" | "indent" | "outdent";

/** Where a move button sends the item: {parent_id, position} for /move, or null when it cannot move that way. */
export function moveTarget(items: WbsItem[], it: WbsItem, dir: MoveDir): { parent_id: string | null; position: number | null } | null {
  const sib = siblings(items, it);
  const i = sib.findIndex((x) => x.id === it.id);
  if (dir === "up") return i > 0 ? { parent_id: it.parent_id, position: i - 1 } : null;
  if (dir === "down") return i < sib.length - 1 ? { parent_id: it.parent_id, position: i + 1 } : null;
  if (dir === "indent") {
    const prev = sib[i - 1];
    return prev && prev.kind !== "MILESTONE" ? { parent_id: prev.id, position: null } : null;
  }
  if (!it.parent_id) return null;
  const parent = items.find((x) => x.id === it.parent_id);
  if (!parent) return null;
  const pi = siblings(items, parent).findIndex((x) => x.id === parent.id);
  return { parent_id: parent.parent_id, position: pi + 1 };
}

export interface GanttRange {
  start: string;
  days: number;
}

/** First and last day to draw: every planned / baseline / actual / expected date and today, with 2 days of margin. */
export function ganttRange(items: WbsItem[], today: string): GanttRange | null {
  const ds: string[] = [];
  for (const it of items)
    for (const d of [it.planned_start, it.planned_end, it.baseline_start, it.baseline_end, it.actual_start, it.actual_end, it.expected_start, it.expected_end])
      if (d) ds.push(d);
  if (!ds.length) return null;
  ds.push(today);
  ds.sort();
  const start = addDays(ds[0], -2);
  return { start, days: dayDiff(start, ds[ds.length - 1]) + 5 };
}

/** Elbow path from (x1,y1) to (x2,y2) for a dependency arrow; goes around when the target is left of the source. */
export function depPath(x1: number, y1: number, x2: number, y2: number, gap = 8): string {
  if (x2 - x1 >= 2 * gap) {
    const mx = x1 + gap;
    return `M${x1},${y1} H${mx} V${y2} H${x2}`;
  }
  const midY = y1 + (y2 > y1 ? 1 : -1) * 12;
  return `M${x1},${y1} H${x1 + gap} V${midY} H${x2 - gap} V${y2} H${x2}`;
}

/** Which end of each bar a dependency connects: FS = predecessor end → successor start, etc. */
export function depEnds(type: DepType): { from: "start" | "end"; to: "start" | "end" } {
  return { FS: { from: "end", to: "start" }, SS: { from: "start", to: "start" }, FF: { from: "end", to: "end" }, SF: { from: "start", to: "end" } }[type] as {
    from: "start" | "end";
    to: "start" | "end";
  };
}

export function lagText(lag: number): string {
  return lag === 0 ? "" : lag > 0 ? ` +${lag}일` : ` ${lag}일`;
}

/** 'yyyy-mm-dd' → 'm/d' */
export const md = (iso: string | null) => (iso ? `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}` : "-");
