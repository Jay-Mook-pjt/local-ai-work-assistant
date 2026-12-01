// What the topbar bell shows (DESIGN.md §9.1): only things that already exist in the data — pending approval
// requests, workflow steps waiting for a person, overdue tasks and running AI jobs. Nothing is computed here.
import { request } from "@/services/api";
import { getDashboard } from "@/services/meetings";
import { pendingSteps } from "@/services/workflows";

export type ApprovalBrief = { id: string; kind: string; project_id: string | null; target_type: string | null; target_id: string | null; title: string; created_at: string };

export const pendingApprovals = () => request<ApprovalBrief[]>("/api/approvals?status=PENDING");

const KIND_LABEL: Record<string, string> = {
  REQ_APPROVAL: "요구사항 승인",
  REQ_CANDIDATE: "요구사항 후보",
  CR_APPROVAL: "변경 요청 승인",
  CR_CANDIDATE: "변경 요청 후보",
  DELIVERABLE_APPROVAL: "산출물 승인",
  WBS_BASELINE: "기준 일정 확정",
  TASK_STATUS: "업무 상태 변경",
  TASK_ASSIGNEE: "담당자 변경",
  TASK_DUE: "마감일 변경",
};

/** Where a pending request is decided (the screen that already has the approve / reject buttons). */
export function approvalHref(a: ApprovalBrief): string {
  if (a.target_type === "meeting" && a.target_id) return `/meetings/${a.target_id}`;
  const tab: Record<string, string> = {
    REQ_APPROVAL: "requirements",
    REQ_CANDIDATE: "requirements",
    CR_APPROVAL: "changes",
    CR_CANDIDATE: "changes",
    DELIVERABLE_APPROVAL: "deliverables",
    WBS_BASELINE: "wbs",
  };
  if (a.project_id && tab[a.kind]) return `/projects/${a.project_id}?tab=${tab[a.kind]}`;
  if (a.kind.startsWith("TASK_")) return a.project_id ? `/tasks?project=${a.project_id}` : "/tasks";
  return a.project_id ? `/projects/${a.project_id}` : "/";
}

export const approvalLabel = (kind: string) => KIND_LABEL[kind] ?? "승인 요청";

export type NotificationDetail = {
  approvals: ApprovalBrief[];
  steps: Awaited<ReturnType<typeof pendingSteps>>;
  overdue: number;
  running: { id: string; title: string; meetingId: string; status: string }[];
};

export async function loadNotifications(): Promise<NotificationDetail> {
  const [approvals, steps, dash] = await Promise.all([
    pendingApprovals().catch(() => []),
    pendingSteps().catch(() => []),
    getDashboard().catch(() => null),
  ]);
  return {
    approvals,
    steps,
    overdue: dash?.overview?.overdue_tasks ?? 0,
    running: (dash?.active_jobs ?? []).map((j) => ({ id: j.id, title: j.meeting_title, meetingId: j.meeting_id, status: j.status })),
  };
}
