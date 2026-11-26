// Project Memory (PHASE 8). Mirrors backend/app/schemas/project.py.

export const PROJECT_STATUSES = ["PLANNED", "IN_PROGRESS", "ON_HOLD", "COMPLETED", "ARCHIVED"] as const;
export type ProjectStatus = (typeof PROJECT_STATUSES)[number];

/** Project-level task statuses; legacy meeting statuses (PENDING / IN_PROGRESS / DONE) stay valid. */
export type TaskStatus = "PENDING" | "IN_PROGRESS" | "COMPLETED" | "DELAYED" | "ON_HOLD" | "CANCELLED" | "UNKNOWN" | "DONE";
export const CLOSED_TASK_STATUSES: readonly TaskStatus[] = ["DONE", "COMPLETED", "CANCELLED"];

/** PROPOSED = AI suggestion not yet applied; CONFIRMED = user approved. */
export type ReviewStatus = "PROPOSED" | "CONFIRMED" | "REJECTED";

export interface ProjectInput {
  name: string;
  project_code: string;
  description: string;
  customer_name: string;
  manager: string;
  start_date: string | null;
  end_date: string | null;
  status: ProjectStatus;
  keywords: string[];
  goal: string;
  /** the user's own notes (not AI output) */
  memo: string;
  /** SI-C: scope of work (omitted by older forms → kept on the server) */
  scope?: string | null;
}

export interface Project extends ProjectInput {
  id: string;
  created_at: string;
  updated_at: string;
  meeting_count: number;
  open_action_count: number;
  last_meeting_date: string | null;
  closed_at?: string | null;
  closing_note?: string | null;
}

export interface ProjectFilters {
  q?: string;
  status?: ProjectStatus | "ACTIVE" | "ALL";
}

export interface ProjectDeletePreview {
  project_id: string;
  project_code: string;
  meetings_unlinked: number;
  action_items_unlinked: number;
  decisions_deleted: number;
  issues_deleted: number;
  relations_deleted: number;
  memories_deleted: number;
  /** uploaded work documents: kept, project link removed */
  documents_unlinked?: number;
  /** SI-E: why the project cannot be deleted (it can still be archived) */
  blocked_reason?: string | null;
  confirm_with: string;
}

export interface SourceMeeting {
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
}

export interface RecordedDecision extends SourceMeeting {
  content: string;
  evidence: string;
  timestamp: string;
}

export interface RecordedIssue extends SourceMeeting {
  content: string;
  kind: "open_issue" | "next_meeting_check";
}

export interface ProjectDecision {
  id: string;
  meeting_id: string | null;
  decision_content: string;
  decision_date: string | null;
  status: string;
  source_timestamp: string;
  evidence: string;
  previous_decision_id: string | null;
  review_status: ReviewStatus;
  created_at: string;
  meeting_title?: string | null;
  meeting_date?: string | null;
}

export interface ProjectIssue {
  id: string;
  meeting_id: string | null;
  issue_title: string;
  issue_description: string;
  severity: string;
  status: string;
  assignee: string;
  source_timestamp: string;
  evidence: string;
  review_status: ReviewStatus;
  created_at: string;
  meeting_title?: string | null;
  meeting_date?: string | null;
}

export interface ProjectMemory {
  id: string;
  memory_type: string;
  memory_content: string;
  source_meeting_id: string | null;
  source_record_id: string | null;
  importance: number;
  review_status: ReviewStatus;
  created_at: string;
  meeting_title?: string | null;
  meeting_date?: string | null;
}

/** Generated minutes DOCX of one of the project's meetings. */
export interface ProjectExport extends SourceMeeting {
  id: string;
  filename: string;
  size_bytes: number;
  created_at: string;
}

export interface ProjectActionItem extends SourceMeeting {
  id: string;
  task: string;
  assignee: string;
  deadline: string;
  status: TaskStatus;
  evidence: string;
  timestamp: string;
}

export interface ProjectDecisions {
  confirmed: ProjectDecision[];
  recorded: RecordedDecision[];
}

export interface ProjectIssues {
  confirmed: ProjectIssue[];
  recorded: RecordedIssue[];
}

// ---- Past-meeting search (PHASE 8-4) ----

export interface HistorySearchInput {
  title?: string;
  agenda?: string[];
  purpose?: string;
  instructions?: string;
  meeting_date?: string | null;
  exclude_meeting_id?: string | null;
  date_from?: string | null;
  max_meetings?: number;
}

export interface PastMeetingRef extends SourceMeeting {
  score: number;
  relevance_reason: string;
  matched_terms: string[];
  open_action_count: number;
  related_decision_count: number;
}

/** One cited record of an earlier meeting. */
export interface PastReference extends SourceMeeting {
  source_type: string;
  source_record_id: string;
  relevance_reason: string;
  text: string;
  timestamp: string;
  score: number;
  assignee?: string | null;
  deadline?: string | null;
  status?: TaskStatus | string | null;
  evidence?: string | null;
}

export interface HistoryContext {
  project_id: string;
  query_terms: string[];
  searched_meetings: number;
  related_meetings: PastMeetingRef[];
  evidence: PastReference[];
  pending_action_items: PastReference[];
  previous_decisions: PastReference[];
  related_issues: PastReference[];
}

// ---- Project memory proposals (PHASE 8-5) ----

export type MemoryKind = "DECISION" | "ISSUE" | "SUMMARY" | "TASK_STATUS" | "DECISION_CHANGE" | "ISSUE_STATUS" | "TASK_ASSIGNEE" | "TASK_DUE";
export const CHANGE_KINDS: readonly MemoryKind[] = ["TASK_STATUS", "DECISION_CHANGE", "ISSUE_STATUS", "TASK_ASSIGNEE", "TASK_DUE"];

export interface MemoryProposal {
  key: string;
  kind: MemoryKind;
  content: string;
  evidence: string;
  timestamp: string;
  similar_confirmed: (SourceMeeting & { record_id: string; content: string })[];
  /** PHASE 8-6 change proposals: the EARLIER record that would change (before → after) */
  target?: (SourceMeeting & { record_id: string; content: string }) | null;
  before?: string | null;
  after?: string | null;
  editable?: boolean;
}

export interface MemoryRecord {
  id: string;
  kind: MemoryKind;
  content: string;
  review_status: ReviewStatus;
  created_at: string;
}

export interface MemoryProposals {
  meeting_id: string;
  project_id: string;
  has_minutes: boolean;
  proposals: MemoryProposal[];
  confirmed: MemoryRecord[];
}

export interface MemoryApplyItem {
  key: string;
  action: "accept" | "reject";
  content?: string;
}
