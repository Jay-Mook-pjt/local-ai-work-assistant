// SI-E: requirements and change requests. Mirrors backend/app/api/si_req.py.
import type { AiJob } from "@/types/ai";
import type { Verification } from "@/types/quality";

export type ReqStatus = "DRAFT" | "REVIEW" | "APPROVED" | "IN_PROGRESS" | "IMPLEMENTED" | "VERIFIED" | "REJECTED" | "DEFERRED";
export type ReqCategory = "FUNCTIONAL" | "NON_FUNCTIONAL" | "INTERFACE" | "DATA" | "SECURITY" | "PERFORMANCE" | "OTHER";
export type ReqPriority = "HIGH" | "MEDIUM" | "LOW";
export type CrStatus = "DRAFT" | "SUBMITTED" | "ANALYZING" | "REVIEW" | "APPROVED" | "REJECTED" | "WITHDRAWN" | "IMPLEMENTED";
export type CrType = "SCOPE_ADD" | "SCOPE_CHANGE" | "SCOPE_REMOVE" | "SCHEDULE" | "TECHNICAL" | "OTHER";
export type ImpactKind = "MODIFY" | "ADD" | "REMOVE" | "RETEST" | "RESCHEDULE" | "REVIEW";
export type ObjType = "REQUIREMENT" | "CHANGE_REQUEST" | "WBS" | "TASK" | "MEETING" | "DECISION" | "ISSUE" | "DELIVERABLE" | "TEST_CASE" | "TEST_RESULT" | "DEFECT" | "DOCUMENT";

export interface HistoryRow {
  id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  changed_by: string;
  source: string;
  evidence: string | null;
  at: string;
}

export interface Move {
  to: string;
  label: string;
  note_required: boolean;
}

export interface PendingApproval {
  id: string;
  title: string;
  requested_by: string;
  created_at: string;
}

export interface Requirement {
  id: string;
  project_id: string;
  req_no: number;
  req_code: string;
  title: string;
  description: string;
  acceptance_criteria: string | null;
  category: ReqCategory;
  category_label: string;
  priority: ReqPriority;
  owner_user_id: string | null;
  owner: string | null;
  owner_name: string | null;
  status: ReqStatus;
  status_label: string;
  current_version: number;
  change_request_id: string | null;
  source: string;
  source_ref: Record<string, unknown> | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface TraceObj {
  type: ObjType;
  id: string;
  label: string;
  date: string | null;
  type_label: string;
}

export interface TraceLinkItem {
  id: string | null;
  relation: string;
  relation_label: string;
  direction: "in" | "out";
  other: TraceObj;
  origin: "USER" | "AI" | "RULE" | "SYSTEM";
  approval_status: "CONFIRMED" | "PROPOSED" | "REJECTED";
  editable: boolean;
  created_by: string | null;
  note: string | null;
}

export interface LinksOf {
  object: TraceObj;
  links: TraceLinkItem[];
  confirmed: number;
  proposed: number;
}

export interface RequirementDetail extends Requirement {
  versions: { version: number; snapshot: Record<string, string | null>; change_reason: string | null; change_request_id: string | null; approved_by: string; approved_at: string }[];
  diff_from_approved: { field: string; approved: string | null; current: string | null }[];
  history: HistoryRow[];
  pending_approval: PendingApproval | null;
  transitions: Move[];
  can: { edit: boolean; approve: boolean; request_approval: boolean; delete: boolean };
  links: LinksOf | null;
  verification?: Verification;
}

export interface ChangeRequest {
  id: string;
  project_id: string;
  cr_no: number;
  cr_code: string;
  title: string;
  cr_type: CrType;
  type_label: string;
  reason: string;
  description: string;
  before_text: string | null;
  after_text: string | null;
  requester_name: string;
  requested_at: string | null;
  estimated_days: number | null;
  status: CrStatus;
  status_label: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  analyzed_at: string | null;
  created_by: string;
  created_at: string;
  impacts?: Partial<Record<"PROPOSED" | "CONFIRMED" | "DISMISSED" | "SUPERSEDED", number>>;
}

export interface Impact {
  id: string;
  target_type: ObjType;
  type_label: string;
  target_id: string;
  label: string;
  exists: boolean;
  impact_kind: ImpactKind;
  impact_label: string;
  description: string;
  origin: "USER" | "RULE" | "AI";
  depth: number;
  confidence: number | null;
  evidence: { path?: { type: string; id: string; label: string; relation?: string }[]; rule?: string; reason?: string; model?: string } | null;
  status: "PROPOSED" | "CONFIRMED" | "DISMISSED" | "SUPERSEDED";
  confirmed_by: string | null;
}

export interface ScheduleEffect {
  available: boolean;
  reason?: string;
  estimated_days?: number;
  items?: number;
  expected_end_before?: string | null;
  expected_end_after?: string | null;
  shift_days?: number | null;
  project_end?: string | null;
  slip_vs_project_end?: number;
  moved?: { id: string; title: string; before: string; after: string }[];
  note?: string;
}

export interface ChangeRequestDetail extends Omit<ChangeRequest, "impacts"> {
  impacts: Impact[];
  ai_job: AiJob | null;
  history: HistoryRow[];
  pending_approval: PendingApproval | null;
  transitions: Move[];
  schedule: ScheduleEffect;
  follow_ups: { type: ObjType; id: string; label: string; todo: string }[];
  can: { edit: boolean; impact: boolean; analyse: boolean; request_approval: boolean; approve: boolean };
}

export interface TraceRules {
  types: { type: ObjType; label: string; available: boolean }[];
  relations: { relation: string; label: string; pairs: { sources: ObjType[]; targets: ObjType[] }[] }[];
}
