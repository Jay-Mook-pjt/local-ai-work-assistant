import type { Certainty, ThreadState } from "@/types/decisionThread";

export const STATE_ORDER: ThreadState[] = ["CONFLICT", "UNSETTLED", "PROPOSED", "DEFERRED", "CONFIRMED"];
export const STATE_LABEL: Record<ThreadState, string> = { CONFLICT: "충돌", UNSETTLED: "확인 필요", PROPOSED: "제안만 있음", DEFERRED: "보류", CONFIRMED: "확정" };
export const STATE_TONE: Record<ThreadState, string> = {
  CONFLICT: "bg-danger-subtle text-danger-text",
  UNSETTLED: "bg-warning-subtle text-warning-text",
  PROPOSED: "bg-info-subtle text-info-text",
  DEFERRED: "bg-surface-muted text-foreground-secondary",
  CONFIRMED: "bg-success-subtle text-success-text",
};
export const CERTAINTY_LABEL: Record<Certainty, string> = { CONFIRMED: "확정", PROPOSED: "제안·검토", DEFERRED: "보류", UNKNOWN: "판단 보류" };
export const CERTAINTY_TONE: Record<Certainty, string> = {
  CONFIRMED: "bg-success-subtle text-success-text",
  PROPOSED: "bg-info-subtle text-info-text",
  DEFERRED: "bg-surface-muted text-foreground-secondary",
  UNKNOWN: "bg-surface-muted text-foreground-secondary",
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
