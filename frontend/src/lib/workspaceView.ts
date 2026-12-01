// Role-based workspace PHASE 3: small display rules for the role dashboards (tested in workspaceView.test.ts).

const DAY = 86_400_000;
const days = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY);

/** "오늘" · "D-3" · "2일 지남" · null (no date). */
export function dueLabel(due: string | null, today: string): { text: string; tone: "danger" | "warning" | "muted" } | null {
  if (!due) return null;
  const d = days(today, due);
  if (d < 0) return { text: `${-d}일 지남`, tone: "danger" };
  if (d === 0) return { text: "오늘", tone: "warning" };
  return { text: `D-${d}`, tone: d <= 2 ? "warning" : "muted" };
}

export const KIND_LABEL = { WBS: "WBS", DEFECT: "결함", TASK: "회의 업무", TEST: "테스트" } as const;
export const COLUMN_LABEL = { TODO: "대기", IN_PROGRESS: "진행 중", REVIEW: "확인 대기", DONE: "완료" } as const;
export const COLUMNS = ["TODO", "IN_PROGRESS", "REVIEW", "DONE"] as const;
const PRIORITY_RANK: Record<string, number> = { URGENT: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };
export const PRIORITY_LABEL: Record<string, string> = { URGENT: "긴급", HIGH: "높음", MEDIUM: "보통", LOW: "낮음" };

export type TaskFilter = {
  q: string;
  status: "open" | "TODO" | "IN_PROGRESS" | "REVIEW" | "DONE" | "all";
  priority: "all" | "URGENT" | "HIGH" | "MEDIUM" | "LOW" | "none";
  kind: "all" | "WBS" | "DEFECT" | "TASK" | "TEST";
  due: "all" | "overdue" | "today" | "week" | "none";
  sort: "due" | "priority" | "project" | "title";
};
export const DEFAULT_FILTER: TaskFilter = { q: "", status: "open", priority: "all", kind: "all", due: "all", sort: "due" };

type Filterable = { title: string; project_code: string; column: string; priority?: string | null; kind: string; due: string | null; overdue: boolean };

/** My Tasks filters and sort (client side: the list is one user's work). */
export function applyTaskFilter<T extends Filterable>(items: T[], f: TaskFilter, today: string): T[] {
  const we = weekEnd(today);
  const q = f.q.trim().toLowerCase();
  const out = items.filter(
    (i) =>
      (!q || i.title.toLowerCase().includes(q) || i.project_code.toLowerCase().includes(q)) &&
      (f.status === "all" || (f.status === "open" ? i.column !== "DONE" : i.column === f.status)) &&
      (f.priority === "all" || (f.priority === "none" ? !i.priority : i.priority === f.priority)) &&
      (f.kind === "all" || i.kind === f.kind) &&
      (f.due === "all" ||
        (f.due === "overdue" && i.overdue) ||
        (f.due === "today" && i.due === today) ||
        (f.due === "week" && !!i.due && i.due >= today && i.due <= we) ||
        (f.due === "none" && !i.due)),
  );
  const by: Record<TaskFilter["sort"], (a: T, b: T) => number> = {
    due: (a, b) => Number(b.overdue) - Number(a.overdue) || (a.due ?? "9999").localeCompare(b.due ?? "9999"),
    priority: (a, b) => (PRIORITY_RANK[a.priority ?? ""] ?? 9) - (PRIORITY_RANK[b.priority ?? ""] ?? 9),
    project: (a, b) => a.project_code.localeCompare(b.project_code),
    title: (a, b) => a.title.localeCompare(b.title, "ko"),
  };
  return [...out].sort((a, b) => by[f.sort](a, b) || a.title.localeCompare(b.title, "ko"));
}

/** Tab filters of the developer's list. */
export type ItemFilter = "all" | "overdue" | "week" | "progress";
export function filterItems<T extends { due: string | null; overdue: boolean; status: string }>(items: T[], f: ItemFilter, today: string, weekEnd: string): T[] {
  if (f === "overdue") return items.filter((i) => i.overdue);
  if (f === "week") return items.filter((i) => i.due && i.due >= today && i.due <= weekEnd);
  if (f === "progress") return items.filter((i) => i.status === "IN_PROGRESS");
  return items;
}

/** The Sunday of today's week (ISO date). */
export function weekEnd(today: string): string {
  const d = new Date(`${today}T00:00:00Z`);
  const dow = (d.getUTCDay() + 6) % 7; // Monday = 0
  return new Date(d.getTime() + (6 - dow) * DAY).toISOString().slice(0, 10);
}
