import type { Project, ProjectInput, ProjectStatus, TaskStatus } from "@/types/project";
import { CLOSED_TASK_STATUSES } from "@/types/project";

export const PROJECT_STATUS_LABEL: Record<ProjectStatus, string> = {
  PLANNED: "계획",
  IN_PROGRESS: "진행 중",
  ON_HOLD: "보류",
  COMPLETED: "완료",
  ARCHIVED: "보관",
};

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  PENDING: "대기",
  IN_PROGRESS: "진행 중",
  COMPLETED: "완료",
  DONE: "완료",
  DELAYED: "지연",
  ON_HOLD: "보류",
  CANCELLED: "취소",
  UNKNOWN: "확인 필요",
};

export const isOpenTask = (s: TaskStatus) => !CLOSED_TASK_STATUSES.includes(s);

export const EMPTY_PROJECT: ProjectInput = {
  name: "",
  project_code: "",
  description: "",
  customer_name: "",
  manager: "",
  start_date: null,
  end_date: null,
  status: "PLANNED",
  keywords: [],
  goal: "",
  memo: "",
  scope: "",
};

export const toInput = (p: Project): ProjectInput => ({
  name: p.name,
  project_code: p.project_code,
  description: p.description,
  customer_name: p.customer_name,
  manager: p.manager,
  start_date: p.start_date,
  end_date: p.end_date,
  status: p.status,
  keywords: p.keywords,
  goal: p.goal ?? "",
  memo: p.memo ?? "",
  scope: p.scope ?? "",
});

const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$/;

/** Client-side checks mirroring the backend (which re-validates everything). */
export function validateProject(v: ProjectInput): Partial<Record<keyof ProjectInput, string>> {
  const e: Partial<Record<keyof ProjectInput, string>> = {};
  if (!v.name.trim()) e.name = "프로젝트명을 입력하세요.";
  else if (v.name.trim().length > 200) e.name = "200자 이내로 입력하세요.";
  if (!CODE_RE.test(v.project_code.trim())) e.project_code = "영문·숫자로 시작하고 영문·숫자·-·_만 사용 (50자 이내)";
  if (v.start_date && v.end_date && v.end_date < v.start_date) e.end_date = "종료 예정일은 시작일 이후여야 합니다.";
  return e;
}

/** The delete button stays disabled until the user re-types the exact project code. */
export const canConfirmDelete = (typed: string, code: string) => typed.trim() === code;
