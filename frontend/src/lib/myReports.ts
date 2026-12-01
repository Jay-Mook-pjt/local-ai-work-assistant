// Role-based workspace PHASE 8: the period of a personal work report from the chosen day.
import type { PersonalKind } from "@/types/report";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Daily: that day. Weekly: Monday – Sunday of that day's week. */
export function periodOf(kind: PersonalKind, day: string): { period_start: string; period_end: string } {
  if (kind === "DAILY_PERSONAL") return { period_start: day, period_end: day };
  const d = new Date(`${day}T00:00:00`);
  const monday = new Date(d);
  monday.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  const sunday = new Date(monday);
  sunday.setDate(monday.getDate() + 6);
  return { period_start: iso(monday), period_end: iso(sunday) };
}

export const todayIso = () => iso(new Date());
