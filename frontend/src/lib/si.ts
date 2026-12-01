import { PROJECT_STATUS_LABEL } from "@/lib/project";
import type { OrgHistory, Permission, PhaseStatus, PortfolioRow, ProjectRole } from "@/types/si";

export const PROJECT_ROLES: ProjectRole[] = ["PM", "PL", "DEVELOPER", "MEMBER", "TESTER"];
export const PROJECT_ROLE_LABEL: Record<ProjectRole, string> = { PM: "PM", PL: "PL", DEVELOPER: "개발자", MEMBER: "구성원", TESTER: "테스트 담당" };
export const PHASE_STATUSES: PhaseStatus[] = ["PLANNED", "IN_PROGRESS", "DONE"];
export const PHASE_STATUS_LABEL: Record<PhaseStatus, string> = { PLANNED: "예정", IN_PROGRESS: "진행 중", DONE: "완료" };

export const can = (perms: Permission[] | undefined, p: Permission) => !!perms?.includes(p);

/** 0.456 → "46%"; null → "-" */
export function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "-" : `${Math.round(v * 100)}%`;
}

/** Completion vs. elapsed time, in words (null when either is unknown). */
export function scheduleGap(r: Pick<PortfolioRow, "completion_rate" | "period">): string | null {
  const done = r.completion_rate;
  const elapsed = r.period?.elapsed_rate ?? null;
  if (done === null || elapsed === null) return null;
  const gap = Math.round((elapsed - done) * 100);
  if (gap >= 20) return `기간 대비 ${gap}%p 뒤처짐`;
  if (gap <= -10) return `기간보다 ${-gap}%p 앞섬`;
  return "기간과 비슷";
}

/** Phase dates must be in order; returns a message or null. */
export function phaseDateError(start: string | null | undefined, end: string | null | undefined, label: string): string | null {
  return start && end && start > end ? `${label} 시작일이 종료일보다 늦습니다.` : null;
}

const FIELD_LABEL: Record<string, string> = {
  project_role: "역할",
  responsibility: "담당 업무",
  left_at: "구성원 제외",
  name: "이름",
  status: "상태",
  seq: "순서",
  planned_start: "계획 시작",
  planned_end: "계획 종료",
  actual_start: "실적 시작",
  actual_end: "실적 종료",
  deleted_at: "삭제",
  closed_at: "종료일",
  closing_note: "종료 메모",
};
const TARGET_LABEL: Record<OrgHistory["target_type"], string> = { PROJECT: "프로젝트", PROJECT_MEMBER: "구성원", PROJECT_PHASE: "단계" };
const VALUE_LABEL: Record<OrgHistory["target_type"], Record<string, string>> = {
  PROJECT: PROJECT_STATUS_LABEL,
  PROJECT_MEMBER: PROJECT_ROLE_LABEL,
  PROJECT_PHASE: PHASE_STATUS_LABEL,
};

const show = (h: OrgHistory, v: string | null) => {
  if (v === null || v === "") return "없음";
  if (h.field.endsWith("_at")) return v.slice(0, 10);
  return VALUE_LABEL[h.target_type][v] ?? v;
};

/** "구성원 · 역할: PL → 구성원" */
export function historyLine(h: OrgHistory, names: Record<string, string> = {}): string {
  const who = names[h.target_id] ? ` ${names[h.target_id]}` : "";
  const f = FIELD_LABEL[h.field] ?? h.field;
  if (h.field === "deleted_at") return `${TARGET_LABEL[h.target_type]}${who} 삭제`;
  if (h.field === "left_at") return h.new_value ? `구성원${who} 제외` : `구성원${who} 다시 참여`;
  if (h.field === "name" && h.old_value === null) return `${TARGET_LABEL[h.target_type]} 추가: ${h.new_value ?? ""}`;
  if (h.old_value === null && h.target_type !== "PROJECT") return `${TARGET_LABEL[h.target_type]}${who} 추가 · ${f}: ${show(h, h.new_value)}`;
  return `${TARGET_LABEL[h.target_type]}${who} · ${f}: ${show(h, h.old_value)} → ${show(h, h.new_value)}`;
}
