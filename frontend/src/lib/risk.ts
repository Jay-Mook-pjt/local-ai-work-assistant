import type { OverallLevel, RiskLevelSetting, RiskSignal, RiskThresholdValues, RiskType } from "@/types/risk";

export const RISK_TYPES: RiskType[] = [
  "SCHEDULE_DELAY",
  "DELIVERABLE_OVERDUE",
  "DELIVERABLE_MISSING",
  "TRACE_GAP",
  "CONFLICTING_REQUIREMENT",
  "REPEATED_DELAY",
  "REPEATED_RESCHEDULE",
  "REPEATED_ISSUE",
  "LONG_OPEN",
  "LONG_UNDECIDED",
  "NO_ASSIGNEE",
];

export const LEVEL_TONE: Record<OverallLevel, string> = {
  HIGH: "bg-danger-subtle text-danger-text",
  MEDIUM: "bg-warning-subtle text-warning-text",
  LOW: "bg-info-subtle text-info-text",
  UNDETERMINED: "bg-surface-muted text-foreground-secondary",
  NONE: "bg-success-subtle text-success-text",
};

export const TARGET_LABEL = { TASK: "업무", ISSUE: "이슈", DECISION: "결정", WBS: "WBS", DELIV: "산출물", DELIV_TYPE: "산출물 유형", REQ: "요구사항" } as const;

/** "23일 (기준: 낮음 14 · 보통 30 · 높음 60일)" — the measured value next to the thresholds it was compared with. */
export function valueLine(s: Pick<RiskSignal, "value" | "unit" | "measure" | "threshold">): string {
  const t = s.threshold;
  const basis = t.low !== undefined ? ` (기준: 낮음 ${t.low} · 보통 ${t.medium} · 높음 ${t.high}${s.unit})` : "";
  return `${s.measure} ${s.value}${s.unit}${basis}`;
}

/** Client-side check of one signal's thresholds; mirrors the server rules (the server checks again). */
export function thresholdError(type: RiskType, v: RiskLevelSetting, label: string): string | null {
  const nums = [v.low, v.medium, v.high];
  if (nums.some((n) => !Number.isInteger(n) || n < 0 || n > 365)) return `${label}: 기준값은 0~365 사이 정수여야 합니다.`;
  if (!(v.low <= v.medium && v.medium <= v.high)) return `${label}: 낮음 ≤ 보통 ≤ 높음 순서여야 합니다.`;
  if ((type === "REPEATED_ISSUE" || type === "REPEATED_RESCHEDULE" || type === "REPEATED_DELAY") && v.low < 2) return `${label}: 반복은 2회 이상부터 셉니다.`;
  return null;
}

export function thresholdsError(values: RiskThresholdValues, labels: Record<RiskType, string>): string | null {
  if (!Number.isInteger(values.min_meetings) || values.min_meetings < 1 || values.min_meetings > 20) return "판단에 필요한 최소 회의 수는 1~20 사이 정수여야 합니다.";
  for (const t of RISK_TYPES) {
    const e = thresholdError(t, values[t], labels[t] ?? t);
    if (e) return e;
  }
  return null;
}

export function sameThresholds(a: RiskThresholdValues, b: RiskThresholdValues): boolean {
  if (a.min_meetings !== b.min_meetings) return false;
  return RISK_TYPES.every((t) => (["enabled", "low", "medium", "high"] as const).every((k) => a[t][k] === b[t][k]));
}
