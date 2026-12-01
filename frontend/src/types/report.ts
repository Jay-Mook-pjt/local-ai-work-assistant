import type { ChatSource } from "@/types/chat";

export const REPORT_KINDS = ["WEEKLY", "MONTHLY", "PROJECT", "MEETING", "TECH", "ISSUE", "TASK_RESULT", "CHANGE", "TEST", "DELIVERABLE", "COMPLETION"] as const;
export type ReportKind = (typeof REPORT_KINDS)[number];

export interface ReportKindInfo {
  kind: ReportKind;
  label: string;
  scope: "MULTI" | "SINGLE" | "MEETING";
  needs_topic: boolean;
  sections: string[];
  si?: boolean;
  section_keys?: { key: string; title: string }[];
}

export type PersonalKind = "DAILY_PERSONAL" | "WEEKLY_PERSONAL"; // role-based workspace PHASE 8 (/me/reports)
export const isPersonal = (kind: string): kind is PersonalKind => kind === "DAILY_PERSONAL" || kind === "WEEKLY_PERSONAL";

export interface Report {
  id: string;
  kind: ReportKind | PersonalKind;
  kind_label: string;
  title: string;
  project_id: string | null;
  project_name: string | null;
  project_ids: string[] | null;
  meeting_id: string | null;
  topic: string | null;
  assignee: string | null;
  period_start: string | null;
  period_end: string | null;
  status: "DRAFT" | "FINAL";
  current_version: number;
  generation: "PENDING" | "READY" | "FAILED";
  generation_message: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  finalized_at: string | null;
  template_id?: string | null;
  template_name?: string | null;
  /** PHASE 8: a personal report's owner, and what the signed-in user may do (the backend checks again) */
  owner_user_id?: string | null;
  owner_name?: string | null;
  can_edit?: boolean;
  can_finalize?: boolean;
}

export interface ReportSection {
  key: string;
  title: string;
  body: string;
}

export interface ReportTable {
  title: string;
  columns: string[];
  rows: string[][];
}

export interface VersionSummary {
  version: number;
  origin: "AI" | "RECORDS" | "USER" | "RESTORE";
  created_by: string;
  note: string | null;
  llm_model: string | null;
  created_at: string;
}

export interface ReportVersion extends VersionSummary {
  content: { sections: ReportSection[]; tables: ReportTable[]; facts?: string[] };
  sources: ChatSource[];
  notes: string[] | null;
}

export interface ReportDetail extends Report {
  version: ReportVersion | null;
}

export interface ReportCreate {
  kind: ReportKind;
  project_id?: string | null;
  project_ids?: string[] | null;
  meeting_id?: string | null;
  topic?: string | null;
  assignee?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  title?: string | null;
  template_id?: string | null;
}

// ---- SI-J: templates ----

export interface TemplateSection {
  key: string;
  title: string;
  guide: string | null;
}

export interface ReportTemplate {
  id: string;
  kind: ReportKind;
  kind_label: string;
  name: string;
  project_id: string | null;
  builtin: boolean;
  sections: TemplateSection[];
  docx_filename: string | null;
  docx_size: number | null;
  active: boolean;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
  can?: { manage: boolean };
}
