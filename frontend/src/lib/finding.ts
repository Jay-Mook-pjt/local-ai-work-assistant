import type { FindingType } from "@/types/finding";

export const TYPE_LABEL: Record<FindingType, string> = {
  NEW: "신규",
  CONTINUED: "계속",
  COMPLETED: "완료",
  DELAYED: "지연",
  CHANGED: "변경",
  CONFLICT: "충돌",
  NEEDS_CONFIRMATION: "확인 필요",
};

/** Display order: what needs attention first. */
export const TYPE_ORDER: FindingType[] = ["CONFLICT", "NEEDS_CONFIRMATION", "CHANGED", "DELAYED", "CONTINUED", "NEW", "COMPLETED"];

export const TYPE_TONE: Record<FindingType, string> = {
  CONFLICT: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  NEEDS_CONFIRMATION: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  CHANGED: "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300",
  DELAYED: "bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300",
  CONTINUED: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  NEW: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  COMPLETED: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};

export const TARGET_LABEL = { TASK: "업무", DECISION: "결정", ISSUE: "이슈" } as const;

export const REVIEW_LABEL: Record<string, string | null> = { INFO: null, PROPOSED: "승인 대기", APPLIED: "반영됨", REJECTED: "반려됨" };

/** Sort a list by TYPE_ORDER, keeping the server order inside a type. */
export function byAttention<T extends { finding_type: FindingType }>(items: T[]): T[] {
  return items
    .map((it, i) => ({ it, i }))
    .sort((a, b) => TYPE_ORDER.indexOf(a.it.finding_type) - TYPE_ORDER.indexOf(b.it.finding_type) || a.i - b.i)
    .map((x) => x.it);
}
