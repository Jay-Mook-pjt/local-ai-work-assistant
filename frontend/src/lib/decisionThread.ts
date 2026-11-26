import type { Certainty, ThreadState } from "@/types/decisionThread";

export const STATE_ORDER: ThreadState[] = ["CONFLICT", "UNSETTLED", "PROPOSED", "DEFERRED", "CONFIRMED"];
export const STATE_LABEL: Record<ThreadState, string> = { CONFLICT: "충돌", UNSETTLED: "확인 필요", PROPOSED: "제안만 있음", DEFERRED: "보류", CONFIRMED: "확정" };
export const STATE_TONE: Record<ThreadState, string> = {
  CONFLICT: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  UNSETTLED: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  PROPOSED: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  DEFERRED: "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300",
  CONFIRMED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
};
export const CERTAINTY_LABEL: Record<Certainty, string> = { CONFIRMED: "확정", PROPOSED: "제안·검토", DEFERRED: "보류", UNKNOWN: "판단 보류" };
export const CERTAINTY_TONE: Record<Certainty, string> = {
  CONFIRMED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  PROPOSED: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  DEFERRED: "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300",
  UNKNOWN: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
};
export const BY_LABEL: Record<string, string> = { RULE: "표현 규칙", APPROVED: "사용자 승인", USER: "사용자 지정", AI: "AI 추정" };

/** "11월 20일 → 11월 25일" style summary of a thread's values over time (dates first). */
export function valueTrail(items: { values: Record<string, string[]> }[]): string | null {
  for (const k of ["date", "week", "num"]) {
    const seq = items.map((i) => (i.values[k] ?? []).join(", ")).filter(Boolean);
    const dedup = seq.filter((v, i) => i === 0 || v !== seq[i - 1]);
    if (dedup.length > 1) return dedup.map((v) => (k === "date" ? v.replace(/(\d+)\/(\d+)/g, "$1월 $2일") : v)).join(" → ");
  }
  return null;
}
