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
  CONFLICT: "bg-danger-subtle text-danger-text",
  NEEDS_CONFIRMATION: "bg-warning-subtle text-warning-text",
  CHANGED: "bg-ai-subtle text-ai-text",
  DELAYED: "bg-warning-subtle text-warning-text",
  CONTINUED: "bg-info-subtle text-info-text",
  NEW: "bg-success-subtle text-success-text",
  COMPLETED: "bg-surface-muted text-foreground-secondary",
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
