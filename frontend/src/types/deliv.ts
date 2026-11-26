// SI-F: deliverables. Mirrors backend/app/api/si_deliv.py.
import type { HistoryRow, Move, PendingApproval } from "@/types/req";

export type DelivStatus = "PLANNED" | "WRITING" | "REVIEW" | "APPROVED" | "SUBMITTED" | "REJECTED";

export interface DelivType {
  id: string;
  project_id: string | null;
  code: string;
  name: string;
  default_phase: string | null;
  required_default: boolean;
  seq: number;
  active: boolean;
  common: boolean;
}

export interface Deliverable {
  id: string;
  project_id: string;
  type_id: string;
  type_name: string;
  type_code: string | null;
  title: string;
  description: string | null;
  phase_id: string | null;
  phase: string | null;
  author_user_id: string | null;
  author_name: string | null;
  author: string | null;
  reviewer_user_id: string | null;
  reviewer_name: string | null;
  reviewer: string | null;
  approver_user_id: string | null;
  approver_name: string | null;
  approver: string | null;
  due_date: string | null;
  status: DelivStatus;
  status_label: string;
  required: boolean;
  current_version: number;
  submitted_at: string | null;
  submitted_to: string | null;
  overdue: boolean;
  days_overdue: number;
}

export interface DelivVersion {
  version: number;
  document_id: string;
  filename: string;
  file_type: string;
  size_bytes: number;
  text_status: string;
  note: string | null;
  created_by: string;
  created_at: string;
}

export interface DeliverableDetail extends Deliverable {
  versions: DelivVersion[];
  transitions: Move[];
  roles: ("author" | "reviewer" | "approver")[];
  pending_approval: PendingApproval | null;
  can: { edit: boolean; upload: boolean; approve: boolean; request_approval: boolean; delete: boolean };
  history: HistoryRow[];
}

export interface DelivGaps {
  today: string;
  judged: boolean;
  note: string | null;
  missing: { type_id: string; type_name: string; phase: string; phase_id: string; reason: string }[];
  overdue: { id: string; title: string; type_name: string; due_date: string; days_overdue: number; status: DelivStatus; status_label: string; required: boolean }[];
  counts: Record<DelivStatus, number>;
  total: number;
  required_done: number;
  required_total: number;
}
