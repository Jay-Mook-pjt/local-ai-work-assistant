import type { DelivStatus, Deliverable } from "@/types/deliv";

export const DELIV_STATUSES: DelivStatus[] = ["PLANNED", "WRITING", "REVIEW", "APPROVED", "SUBMITTED", "REJECTED"];
export const DELIV_STATUS_LABEL: Record<DelivStatus, string> = { PLANNED: "작성 예정", WRITING: "작성 중", REVIEW: "검토", APPROVED: "승인", SUBMITTED: "제출 완료", REJECTED: "반려" };
export const DELIV_STATUS_TONE: Record<DelivStatus, string> = {
  PLANNED: "bg-surface-muted text-foreground-secondary",
  WRITING: "bg-info-subtle text-info-text",
  REVIEW: "bg-warning-subtle text-warning-text",
  APPROVED: "bg-primary-subtle text-primary",
  SUBMITTED: "bg-success-subtle text-success-text",
  REJECTED: "bg-danger-subtle text-danger-text",
};

/** Due-date cell text: "11/30 (3일 지남)" / "11/30 (D-2)" / "-" */
export function dueText(d: Pick<Deliverable, "due_date" | "overdue" | "days_overdue" | "status">, today: string): string {
  if (!d.due_date) return "-";
  const md = `${+d.due_date.slice(5, 7)}/${+d.due_date.slice(8, 10)}`;
  if (d.overdue) return `${md} (${d.days_overdue}일 지남)`;
  if (d.status === "APPROVED" || d.status === "SUBMITTED") return md;
  const left = Math.round((Date.UTC(+d.due_date.slice(0, 4), +d.due_date.slice(5, 7) - 1, +d.due_date.slice(8, 10)) - Date.UTC(+today.slice(0, 4), +today.slice(5, 7) - 1, +today.slice(8, 10))) / 86_400_000);
  return left === 0 ? `${md} (오늘)` : `${md} (D-${left})`;
}

export function fileSize(n: number): string {
  return n < 1024 ? `${n}B` : n < 1024 * 1024 ? `${Math.round(n / 1024)}KB` : `${(n / 1024 / 1024).toFixed(1)}MB`;
}
