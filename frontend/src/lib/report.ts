import type { ReportKind } from "@/types/report";

export const ORIGIN_LABEL = { AI: "AI 초안", RECORDS: "기록 목록 초안", USER: "사용자 수정", RESTORE: "이전 버전 복원" } as const;

/** Monday–Sunday of the week containing `d`, and the calendar month — as YYYY-MM-DD (local time). */
export function presetPeriod(preset: "this_week" | "last_week" | "this_month" | "last_month", d = new Date()): [string, string] {
  const iso = (x: Date) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const monday = new Date(day);
  monday.setDate(day.getDate() - ((day.getDay() + 6) % 7));
  if (preset === "this_week" || preset === "last_week") {
    if (preset === "last_week") monday.setDate(monday.getDate() - 7);
    const sunday = new Date(monday);
    sunday.setDate(monday.getDate() + 6);
    return [iso(monday), iso(sunday)];
  }
  const m = preset === "this_month" ? d.getMonth() : d.getMonth() - 1;
  return [iso(new Date(d.getFullYear(), m, 1)), iso(new Date(d.getFullYear(), m + 1, 0))];
}

export function defaultPreset(kind: ReportKind): "this_week" | "this_month" | null {
  if (kind === "WEEKLY" || kind === "TASK_RESULT") return "this_week";
  if (kind === "MONTHLY") return "this_month";
  return null;
}

/** Lines of a section as the user edits them: same text, so a no-op save is detectable. */
export function sameSections(a: { key: string; body: string; title: string }[], b: { key: string; body: string; title: string }[]): boolean {
  return a.length === b.length && a.every((s, i) => s.key === b[i].key && s.title === b[i].title && s.body.trim() === b[i].body.trim());
}
