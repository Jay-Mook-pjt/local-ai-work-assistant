// Domain types shared by the UI. They mirror the backend API contract planned
// for PHASE 3 (see README "Backend API 설계").

export const JOB_STATUSES = [
  "PENDING",
  "UPLOADED",
  "PREPROCESSING",
  "TRANSCRIBING",
  "ANALYZING",
  "GENERATING",
  "COMPLETED",
  "FAILED",
] as const;
export type JobStatus = (typeof JOB_STATUSES)[number];

/** Statuses the user picks from. "DONE" is the single "완료" choice; COMPLETED (PHASE 8) means the same. */
export const ACTION_STATUSES = ["PENDING", "IN_PROGRESS", "DONE", "DELAYED", "ON_HOLD", "CANCELLED", "UNKNOWN"] as const;
export type ActionStatus = (typeof ACTION_STATUSES)[number] | "COMPLETED";
export const CLOSED_ACTION_STATUSES: readonly ActionStatus[] = ["DONE", "COMPLETED", "CANCELLED"];
export const isClosedAction = (s: ActionStatus) => CLOSED_ACTION_STATUSES.includes(s);

/** Literal used by the AI (and the UI) for anything not stated in the meeting. */
export const UNKNOWN = "미확인";

export interface AudioFileInfo {
  filename: string;
  size_bytes: number;
  duration_seconds: number | null;
  mime_type: string;
}

export interface Job {
  id: string;
  meeting_id: string;
  status: JobStatus;
  llm_model: string | null;
  /** 0–100 */
  progress: number;
  message: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface Meeting {
  id: string;
  title: string;
  /** YYYY-MM-DD */
  meeting_date: string;
  attendees: string[];
  purpose: string;
  agenda: string[];
  instructions: string;
  audio: AudioFileInfo | null;
  status: JobStatus;
  latest_job_id: string | null;
  /** User-given names for diarized speakers: {"화자 1": "김민수 과장"} */
  speaker_names: Record<string, string> | null;
  /** Owning project (PHASE 8); null = not linked */
  project_id?: string | null;
  project?: ProjectRef | null;
  created_at: string;
  updated_at: string;
}

export interface TranscriptSegment {
  /** seconds */
  start: number;
  end: number;
  text: string;
  speaker: string | null;
}

export interface Transcript {
  meeting_id: string;
  language: string;
  model: string;
  segments: TranscriptSegment[];
  created_at: string;
}

export interface DiscussionItem {
  topic: string;
  content: string;
  speaker: string;
  /** HH:MM:SS or 미확인 */
  timestamp: string;
}

export interface Decision {
  content: string;
  /** Supporting quote from the transcript */
  evidence: string;
  timestamp: string;
}

export interface ActionItem {
  /** PHASE 8-6: this task continues an earlier one (same work across meetings) */
  related_action_item_id?: string | null;
  source_meeting_id?: string | null;
  id: string;
  task: string;
  assignee: string;
  deadline: string;
  status: ActionStatus;
  evidence: string;
  timestamp: string;
}

export interface MeetingMinutes {
  meeting_id: string;
  meeting_summary: string;
  discussion_items: DiscussionItem[];
  decisions: Decision[];
  action_items: ActionItem[];
  open_issues: string[];
  next_meeting_checks: string[];
  llm_model: string;
  /** Findings of the automatic grounding check — what the user should verify. */
  review_notes: string[];
  edited: boolean;
  updated_at: string;
  /** Past-meeting references the AI was given (PHASE 8-5); null when none were used. */
  historical_context?: HistoricalContext | null;
  /** Verified continuity with earlier meetings (PHASE 8-6/8-7); AI analysis, changes need approval. */
  continuity_analysis?: ContinuityAnalysis | null;
}

/** Where an earlier record came from (+ what is confirmed now). */
export interface ContinuitySource {
  ref?: string;
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
  source_type?: string;
  source_record_id?: string;
  /** false when the source meeting has been deleted since */
  source_exists?: boolean;
  /** the record's status in the DB now (null if it no longer exists / has no status) */
  current_status?: string | null;
}

export interface ContinuityTask extends ContinuitySource {
  text: string;
  task?: string;
  assignee?: string | null;
  deadline?: string | null;
  previous_status?: string | null;
  status?: string;
  evidence?: string;
  timestamp?: string;
  note?: string;
}

export interface ContinuityDecision extends ContinuitySource {
  before: string;
  after: string;
  change: "REAFFIRMED" | "CHANGED" | "CANCELLED" | "ON_HOLD";
  evidence: string;
  timestamp: string;
}

export interface ContinuityIssue extends ContinuitySource {
  text: string;
  status: string;
  evidence: string;
  timestamp: string;
}

export interface ContinuityAnalysis {
  completed_items: ContinuityTask[];
  ongoing_items: ContinuityTask[];
  delayed_items: ContinuityTask[];
  stopped_items: ContinuityTask[];
  unconfirmed_items: ContinuityTask[];
  carried_over_items: ContinuityTask[];
  new_items: { task: string; assignee: string; deadline: string; timestamp: string }[];
  changed_decisions: ContinuityDecision[];
  reaffirmed_decisions: ContinuityDecision[];
  resolved_issues: ContinuityIssue[];
  unresolved_issues: ContinuityIssue[];
  next_meeting_agenda: string[];
  discussion_links?: { index: number; refs: { ref: string; meeting_id: string; meeting_title: string; meeting_date: string; source_type: string; text: string }[] }[];
}

/** One past record given to the AI as [P#]. */
export interface HistoricalReference {
  ref: string;
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
  source_type: string;
  source_record_id: string;
  relevance_reason: string;
  text: string;
  timestamp: string;
  assignee?: string | null;
  deadline?: string | null;
  status?: string | null;
  evidence?: string | null;
}

export interface HistoricalContext {
  generated_at: string;
  options: AnalyzeOptions;
  query_terms: string[];
  searched_meetings: number;
  related_meetings: { meeting_id: string; meeting_title: string; meeting_date: string; relevance_reason: string; open_action_count: number }[];
  references: HistoricalReference[];
}

/** Project Memory options for one analysis (ignored for meetings without a project). */
export interface AnalyzeOptions {
  use_project_history?: boolean;
  include_pending_actions?: boolean;
  /** null/undefined = choose automatically */
  history_meeting_ids?: string[] | null;
}

export interface DocumentInfo {
  id: string;
  meeting_id: string;
  filename: string;
  size_bytes: number;
  created_at: string;
}

export interface EmailDraft {
  subject: string;
  body: string;
  smtp_ready: boolean;
  smtp_problem: string | null;
  sender: string | null;
}

export interface EmailRequest {
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  attach_docx: boolean;
}

/** Exactly what the server would send; `content_hash` must accompany the send request. */
export interface EmailPreview {
  to: string[];
  cc: string[];
  sender: string | null;
  subject: string;
  body: string;
  attachment_name: string | null;
  content_hash: string;
  smtp_ready: boolean;
  smtp_problem: string | null;
}

export interface EmailHistoryItem {
  id: string;
  meeting_id: string;
  to: string[];
  cc: string[];
  subject: string;
  attachment: string | null;
  status: "SENT" | "FAILED";
  error: string | null;
  sent_at: string;
}

export interface MeetingCreateInput {
  title: string;
  meeting_date: string;
  attendees: string[];
  purpose: string;
  agenda: string[];
  instructions: string;
  /** Optional owning project */
  project_id?: string | null;
}

export interface ProjectRef {
  id: string;
  name: string;
  project_code: string;
  status: string;
}

export interface MeetingFilters {
  q?: string;
  from?: string;
  to?: string;
  status?: JobStatus | "ALL";
  /** project id, "none" (no project) or "ALL" */
  project?: string;
}

/** Action item joined with its meeting, for cross-meeting views. */
export interface ActionItemWithMeeting extends ActionItem {
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
}

export interface DashboardSummary {
  total_meetings: number;
  meetings_this_month: number;
  processing: number;
  open_action_items: number;
  recent_meetings: Meeting[];
  active_jobs: (Job & { meeting_title: string })[];
  recent_documents: (DocumentInfo & { meeting_title: string })[];
  recent_action_items: ActionItemWithMeeting[];
  /** PHASE K additions (projects, week, overdue, decisions, issues, reports, per-project progress) */
  overview?: DashboardOverview;
}

export interface DashboardOverview {
  today: string;
  projects: { total: number; in_progress: number; by_status: Record<string, number> };
  week: { start: string; end: string; meetings: number; tasks_raised: number; tasks_completed: number; tasks_due: number; decisions: number };
  this_week_meetings: { id: string; title: string; meeting_date: string; status: string; project_id: string | null; project_name: string | null }[];
  open_tasks: number;
  overdue_tasks: number;
  overdue: {
    id: string;
    task: string;
    assignee: string;
    display_status: string;
    due_date: string | null;
    deadline: string;
    is_overdue: boolean;
    meeting_id: string;
    meeting_title: string;
    project_name: string | null;
  }[];
  recent_decisions: { content: string; kind: string; status: string; meeting_id: string | null; meeting_title: string | null; meeting_date: string | null; project_name: string | null }[];
  key_issues: {
    content: string;
    kind: string;
    severity: string | null;
    status: string;
    meeting_id: string | null;
    meeting_title: string | null;
    meeting_date: string | null;
    project_name: string | null;
  }[];
  recent_reports: { id: string; title: string; kind_label: string; status: string; generation: string; current_version: number; updated_at: string; project_name: string | null }[];
  project_progress: ProjectProgress[];
  pending: { workflow_steps: number; draft_reports: number; failed_workflows: number };
}

export interface ProjectProgress {
  id: string;
  name: string;
  project_code: string;
  status: string;
  tasks_total: number;
  tasks_done: number;
  tasks_in_progress: number;
  tasks_todo: number;
  tasks_overdue: number;
  open_issues: number;
  meetings: number;
  last_meeting_date: string | null;
}

export interface AppSettings {
  llm_model: string;
  llm_model_source: "env" | "user";
  available_models: string[];
  stt_model: string;
  stt_language: string;
  max_upload_mb: number;
  smtp_configured: boolean;
}

export interface GlossaryTerm {
  id: string;
  term: string;
  description: string;
  /** Spellings speech recognition may produce for this term. */
  aliases: string[];
  updated_at: string;
}

export interface GlossaryInput {
  term: string;
  description: string;
  aliases: string[];
}
