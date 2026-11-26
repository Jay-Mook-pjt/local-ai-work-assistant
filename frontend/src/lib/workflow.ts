import type { ExecutionStatus, StepKind, StepStatus } from "@/types/workflow";

export const EXECUTION_LABEL: Record<ExecutionStatus, string> = {
  RUNNING: "진행 중",
  WAITING: "대기 중",
  COMPLETED: "완료",
  FAILED: "실패",
  REJECTED: "반려",
  CANCELLED: "취소",
};

export const STEP_LABEL: Record<StepStatus, string> = {
  PENDING: "대기",
  RUNNING: "실행 중",
  WAITING: "기다리는 중",
  DONE: "완료",
  FAILED: "실패",
  SKIPPED: "건너뜀",
  REJECTED: "반려",
};

export const KIND_LABEL: Record<StepKind, string> = { AUTO: "자동", WAIT: "작업 대기", APPROVAL: "승인 필요", USER: "직접 처리" };

/** Meeting-pipeline stages (job_steps of the analysis job) in Korean. */
export const SUBSTEP_LABEL: Record<string, string> = {
  PREPROCESSING: "음성 전처리",
  TRANSCRIBING: "음성 인식 · 화자 분리",
  ANALYZING: "과거 회의 조회 · 회의록 · 업무 추출",
};

/** What the person can do on a waiting step. */
export function stepActions(kind: StepKind, status: StepStatus, skippable: boolean): ("approve" | "reject" | "skip")[] {
  if (status !== "WAITING") return [];
  if (kind === "APPROVAL") return ["approve", "reject"];
  return skippable ? ["skip"] : [];
}

export function isActive(s: ExecutionStatus): boolean {
  return s === "RUNNING" || s === "WAITING";
}
