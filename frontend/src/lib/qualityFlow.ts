// Role-based workspace PHASE 7: pure helpers of the test execution, retest and coverage screens.
import type { Tone } from "@/components/ui";
import type { ReqTestState } from "@/types/quality";
import type { ExecItem, RetestHint } from "@/types/qualityFlow";

export type Outcome = "PASS" | "FAIL" | "BLOCKED";

/** Keyboard shortcuts while executing (not while typing in a field). */
export const SHORTCUT: Record<string, Outcome> = { p: "PASS", f: "FAIL", b: "BLOCKED" };

export const OUTCOME_LABEL: Record<Outcome, string> = { PASS: "통과", FAIL: "실패", BLOCKED: "차단" };

/** The same rule as the backend: a failure or block needs a note. */
export function outcomeError(result: Outcome, note: string): string | null {
  return result !== "PASS" && !note.trim() ? "실패·차단은 내용을 적으세요 (무엇이 어떻게 달랐는지)." : null;
}

const runnable = (i: ExecItem) => !i.case.deleted && i.case.status === "ACTIVE";

/** The next case without a result after `from` (wrapping around), else null. */
export function nextUndone(items: ExecItem[], from: string | null): string | null {
  const open = items.filter((i) => runnable(i) && !i.done);
  if (!open.length) return null;
  const at = items.findIndex((i) => i.case.id === from);
  return (open.find((i) => items.indexOf(i) > at) ?? open[0]).case.id;
}

export const HINT_TONE: Record<RetestHint, Tone> = { PASSED_AFTER: "success", FAILED_AFTER: "danger", BLOCKED_AFTER: "warning", NOT_RETESTED: "neutral", NO_CASE: "outline" };

export const STATE_TONE: Record<ReqTestState, Tone> = { PASS: "success", FAIL: "danger", BLOCKED: "warning", NOT_RUN: "neutral", NO_TEST: "outline" };
export const STATE_FILTERS: { id: ReqTestState | "ALL" | "GAP"; label: string }[] = [
  { id: "ALL", label: "전체" },
  { id: "GAP", label: "확인 필요" },
  { id: "NO_TEST", label: "테스트 없음" },
  { id: "FAIL", label: "실패" },
  { id: "BLOCKED", label: "차단" },
  { id: "NOT_RUN", label: "미실행" },
  { id: "PASS", label: "통과" },
];

/** GAP = anything not passing. */
export function matchState(state: ReqTestState, filter: ReqTestState | "ALL" | "GAP"): boolean {
  return filter === "ALL" || (filter === "GAP" ? state !== "PASS" : state === filter);
}
