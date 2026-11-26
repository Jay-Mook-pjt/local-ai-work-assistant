import type { ProjectProgress } from "@/types/meeting";

export type Segment = { key: "done" | "in_progress" | "todo" | "overdue"; label: string; count: number; pct: number };

/** Stacked-bar segments for one project's tasks; percentages are rounded but always add up to 100. */
export function progressSegments(p: ProjectProgress): Segment[] {
  const parts: [Segment["key"], string, number][] = [
    ["done", "완료", p.tasks_done],
    ["in_progress", "진행 중", p.tasks_in_progress],
    ["todo", "대기·보류", p.tasks_todo],
    ["overdue", "지연", p.tasks_overdue],
  ];
  const total = p.tasks_total || 0;
  if (!total) return [];
  const raw = parts.map(([, , n]) => (n / total) * 100);
  const floored = raw.map(Math.floor);
  let rest = 100 - floored.reduce((a, b) => a + b, 0);
  const order = raw.map((v, i) => [v - floored[i], i] as const).sort((a, b) => b[0] - a[0]);
  for (const [, i] of order) {
    if (rest <= 0) break;
    if (parts[i][2] > 0) {
      floored[i] += 1;
      rest -= 1;
    }
  }
  return parts.map(([key, label, count], i) => ({ key, label, count, pct: floored[i] })).filter((s) => s.count > 0);
}

export function completionRate(p: ProjectProgress): number {
  return p.tasks_total ? Math.round((p.tasks_done / p.tasks_total) * 100) : 0;
}

export const PROJECT_STATUS_KO: Record<string, string> = { PLANNED: "계획", IN_PROGRESS: "진행 중", ON_HOLD: "보류", COMPLETED: "완료", ARCHIVED: "보관" };
