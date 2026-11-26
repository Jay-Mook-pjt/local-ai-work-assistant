import type { ChatSource } from "@/types/chat";

export const REPORT_KINDS = ["WEEKLY", "MONTHLY", "PROJECT", "MEETING", "TECH", "ISSUE", "TASK_RESULT"] as const;
export type ReportKind = (typeof REPORT_KINDS)[number];

export interface ReportKindInfo {
  kind: ReportKind;
  label: string;
  scope: "MULTI" | "SINGLE" | "MEETING";
  needs_topic: boolean;
  sections: string[];
}

export interface Report {
  id: string;
  kind: ReportKind;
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
}
