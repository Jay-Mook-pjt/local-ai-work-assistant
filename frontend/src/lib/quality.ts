import type { DefectStatus, ReqTestState, RunCounts, Severity, TestLevel, TestResultValue } from "@/types/quality";

export const LEVELS: TestLevel[] = ["UNIT", "INTEGRATION", "SYSTEM", "UAT"];
export const LEVEL_LABEL: Record<TestLevel, string> = { UNIT: "단위", INTEGRATION: "통합", SYSTEM: "시스템", UAT: "인수" };
export const RESULT_LABEL: Record<TestResultValue, string> = { PASS: "통과", FAIL: "실패", BLOCKED: "차단", NOT_RUN: "미실행" };
export const RESULT_TONE: Record<TestResultValue | "NONE", string> = {
  PASS: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  FAIL: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  BLOCKED: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  NOT_RUN: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  NONE: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};
export const REQ_STATE_TONE: Record<ReqTestState, string> = { ...RESULT_TONE, NO_TEST: "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400" };
export const SEVERITIES: Severity[] = ["CRITICAL", "MAJOR", "MINOR", "TRIVIAL"];
export const SEVERITY_LABEL: Record<Severity, string> = { CRITICAL: "치명", MAJOR: "중대", MINOR: "경미", TRIVIAL: "사소" };
export const SEVERITY_TONE: Record<Severity, string> = {
  CRITICAL: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  MAJOR: "bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300",
  MINOR: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  TRIVIAL: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
};
export const DEFECT_STATUSES: DefectStatus[] = ["NEW", "OPEN", "IN_PROGRESS", "RESOLVED", "VERIFIED", "CLOSED", "REOPENED", "REJECTED"];
export const DEFECT_LABEL: Record<DefectStatus, string> = {
  NEW: "신규", OPEN: "접수", IN_PROGRESS: "조치 중", RESOLVED: "조치 완료", VERIFIED: "확인 완료", CLOSED: "종료", REOPENED: "재발생", REJECTED: "기각",
};
export const DEFECT_TONE: Record<DefectStatus, string> = {
  NEW: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  OPEN: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  IN_PROGRESS: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  RESOLVED: "bg-teal-100 text-teal-800 dark:bg-teal-500/15 dark:text-teal-300",
  VERIFIED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  CLOSED: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  REOPENED: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  REJECTED: "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400",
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
