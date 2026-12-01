import type { DefectStatus, ReqTestState, RunCounts, Severity, TestLevel, TestResultValue } from "@/types/quality";

export const LEVELS: TestLevel[] = ["UNIT", "INTEGRATION", "SYSTEM", "UAT"];
export const LEVEL_LABEL: Record<TestLevel, string> = { UNIT: "단위", INTEGRATION: "통합", SYSTEM: "시스템", UAT: "인수" };
export const RESULT_LABEL: Record<TestResultValue, string> = { PASS: "통과", FAIL: "실패", BLOCKED: "차단", NOT_RUN: "미실행" };
export const RESULT_TONE: Record<TestResultValue | "NONE", string> = {
  PASS: "bg-success-subtle text-success-text",
  FAIL: "bg-danger-subtle text-danger-text",
  BLOCKED: "bg-warning-subtle text-warning-text",
  NOT_RUN: "bg-surface-muted text-foreground-secondary",
  NONE: "bg-surface-muted text-foreground-secondary",
};
export const REQ_STATE_TONE: Record<ReqTestState, string> = { ...RESULT_TONE, NO_TEST: "bg-surface-muted text-muted-foreground" };
export const SEVERITIES: Severity[] = ["CRITICAL", "MAJOR", "MINOR", "TRIVIAL"];
export const SEVERITY_LABEL: Record<Severity, string> = { CRITICAL: "치명", MAJOR: "중대", MINOR: "경미", TRIVIAL: "사소" };
export const SEVERITY_TONE: Record<Severity, string> = {
  CRITICAL: "bg-danger-subtle text-danger-text",
  MAJOR: "bg-warning-subtle text-warning-text",
  MINOR: "bg-info-subtle text-info-text",
  TRIVIAL: "bg-surface-muted text-foreground-secondary",
};
export const DEFECT_STATUSES: DefectStatus[] = ["NEW", "OPEN", "IN_PROGRESS", "RESOLVED", "VERIFIED", "CLOSED", "REOPENED", "REJECTED"];
export const DEFECT_LABEL: Record<DefectStatus, string> = {
  NEW: "신규", OPEN: "접수", IN_PROGRESS: "조치 중", RESOLVED: "조치 완료", VERIFIED: "확인 완료", CLOSED: "종료", REOPENED: "재발생", REJECTED: "기각",
};
export const DEFECT_TONE: Record<DefectStatus, string> = {
  NEW: "bg-info-subtle text-info-text",
  OPEN: "bg-primary-subtle text-primary",
  IN_PROGRESS: "bg-warning-subtle text-warning-text",
  RESOLVED: "bg-success-subtle text-success-text",
  VERIFIED: "bg-success-subtle text-success-text",
  CLOSED: "bg-surface-muted text-foreground-secondary",
  REOPENED: "bg-danger-subtle text-danger-text",
  REJECTED: "bg-surface-muted text-muted-foreground",
};

/** 0.667 → "67%", null → "-" (no requirement to count). */
export const rate = (v: number | null | undefined): string => (v === null || v === undefined ? "-" : `${Math.round(v * 100)}%`);

/** "통과 3 · 실패 1 · 차단 0 · 미실행 2" without the zero parts; "케이스 없음" for an empty run. */
export function countsText(c: RunCounts): string {
  if (!c.total) return "케이스 없음";
  const parts = (["PASS", "FAIL", "BLOCKED", "NOT_RUN"] as const).filter((k) => c[k]).map((k) => `${RESULT_LABEL[k]} ${c[k]}`);
  return parts.join(" · ");
}

/** Stacked bar segments (percent of total) in the order PASS, FAIL, BLOCKED, NOT_RUN; they always add up to 100. */
export function segments(c: RunCounts): { key: TestResultValue; pct: number }[] {
  if (!c.total) return [];
  const keys = ["PASS", "FAIL", "BLOCKED", "NOT_RUN"] as const;
  const raw = keys.map((k) => (c[k] / c.total) * 100);
  const floors = raw.map(Math.floor);
  let rest = 100 - floors.reduce((a, b) => a + b, 0);
  const order = raw.map((v, i) => [v - floors[i], i] as const).sort((a, b) => b[0] - a[0]);
  for (const [, i] of order) {
    if (rest <= 0) break;
    if (c[keys[i]]) {
      floors[i] += 1;
      rest -= 1;
    }
  }
  return keys.map((k, i) => ({ key: k, pct: floors[i] })).filter((s) => s.pct > 0);
}

/** Textarea → steps: one per line, blanks dropped. */
export const parseSteps = (text: string): string[] => text.split("\n").map((s) => s.trim()).filter(Boolean);
