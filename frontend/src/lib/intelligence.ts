import type { Basis } from "@/types/intelligence";

export const BASIS_LABEL: Record<Basis, string> = { RECORD: "기록 기준", MINUTES: "회의록 기준", AI: "AI 추정" };
export const BASIS_HINT: Record<Basis, string> = {
  RECORD: "DB에 저장된 기록을 세거나 규칙으로 찾은 결과입니다.",
  MINUTES: "AI가 작성한 회의록 내용입니다. 회의록에서 수정할 수 있습니다.",
  AI: "로컬 AI의 추정입니다. 검증을 통과한 문장만 표시합니다.",
};
export const BASIS_TONE: Record<Basis, string> = {
  RECORD: "bg-surface-muted text-foreground-secondary",
  MINUTES: "bg-info-subtle text-info-text",
  AI: "bg-ai-subtle text-ai-text",
};

/** 0.333 → "33%"; null → "-" */
export function percent(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? "-" : `${Math.round(rate * 100)}%`;
}

/** "D-12" / "D-day" / "12일 지남" for the remaining days of a period. */
export function remainingLabel(days: number): string {
  if (days > 0) return `D-${days}`;
  if (days === 0) return "D-day";
  return `종료 후 ${-days}일`;
}
