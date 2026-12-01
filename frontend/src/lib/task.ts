import type { DisplayStatus, Priority } from "@/types/task";

export const DISPLAY_STATUS_LABEL: Record<DisplayStatus, string> = {
  TODO: "대기",
  IN_PROGRESS: "진행 중",
  BLOCKED: "보류",
  COMPLETED: "완료",
  CANCELLED: "취소",
};

export const PRIORITY_LABEL: Record<Priority, string> = { LOW: "낮음", MEDIUM: "보통", HIGH: "높음", URGENT: "긴급" };

export const HISTORY_FIELD_LABEL: Record<string, string> = {
  status: "상태",
  assignee: "담당자",
  deadline: "기한(발언)",
  due_date: "마감일",
  start_date: "시작일",
  priority: "우선순위",
  blocked_reason: "보류 사유",
  task: "업무 내용",
  assignee_user_id: "담당 계정",
};

export const HISTORY_SOURCE_LABEL: Record<string, string> = {
  TASKS_SCREEN: "업무 화면",
  MEETING_SCREEN: "회의 화면",
  MINUTES_EDIT: "회의록 편집",
  APPROVAL: "연속성 승인",
};

const STORED_LABEL: Record<string, string> = {
  PENDING: "대기",
  UNKNOWN: "확인 필요",
  IN_PROGRESS: "진행 중",
  DELAYED: "지연",
  ON_HOLD: "보류",
  DONE: "완료",
  COMPLETED: "완료",
  CANCELLED: "취소",
};

/** History values are stored codes / ISO dates; show them in words. */
export function historyValue(field: string, v: string | null): string {
  if (v === null || v === "") return "없음";
  if (field === "status") return STORED_LABEL[v] ?? v;
  if (field === "priority") return PRIORITY_LABEL[v as Priority] ?? v;
  return v;
}

export const MENTION_KIND_LABEL: Record<string, string> = {
  RAISED: "처음 배정",
  CONTINUED: "다시 언급",
  COMPLETED: "완료 보고",
  DELAYED: "지연 언급",
  CHANGED: "변경 언급",
  NEEDS_CONFIRMATION: "확인 필요",
};
