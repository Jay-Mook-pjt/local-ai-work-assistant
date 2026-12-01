// Tasks / decisions / issues across projects (PHASE E). Mirrors backend/app/schemas/task.py.

export const DISPLAY_STATUSES = ["TODO", "IN_PROGRESS", "BLOCKED", "COMPLETED", "CANCELLED"] as const;
export type DisplayStatus = (typeof DISPLAY_STATUSES)[number];
export const PRIORITIES = ["LOW", "MEDIUM", "HIGH", "URGENT"] as const;
export type Priority = (typeof PRIORITIES)[number];

export interface ProjectBrief {
  id: string;
  name: string;
  project_code: string;
}

export interface Task {
  id: string;
  task: string;
  task_description: string | null;
  assignee: string;
  /** the words spoken in the meeting */
  deadline: string;
  /** a date set or confirmed by the user */
  due_date: string | null;
  start_date: string | null;
  priority: Priority | null;
  status: string;
  display_status: DisplayStatus;
  is_overdue: boolean;
  blocked_reason: string | null;
  evidence: string;
  timestamp: string;
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
  project: ProjectBrief | null;
  related_action_item_id: string | null;
  source_meeting_id: string | null;
  edited_by_user: boolean;
  updated_at: string | null;
  possible_duplicates: { id: string; task: string; meeting_id: string; meeting_title: string; meeting_date: string }[];
  repeated_meetings?: number | null; // PI-4: talked about unfinished in this many meetings
  /** role-based workspace PHASE 4: the account behind `assignee` — ACCOUNT linked by a PM/PL, NAME = unique member name match */
  assignee_user_id?: string | null;
  assignee_account?: string | null;
  assignee_link?: "ACCOUNT" | "NAME" | null;
}

export interface TaskFilters {
  project?: string; // id | "none" | "" (all)
  status?: "OPEN" | "ALL" | DisplayStatus;
  assignee?: string;
  due_from?: string;
  due_to?: string;
  overdue?: boolean;
  q?: string;
}

export interface TaskUpdate {
  status?: DisplayStatus;
  assignee?: string;
  due_date?: string;
  start_date?: string;
  priority?: Priority;
  blocked_reason?: string;
  assignee_user_id?: string;
  clear?: ("due_date" | "start_date" | "priority" | "blocked_reason" | "assignee_user_id")[];
}

export interface TaskHistory {
  id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  changed_by: string;
  source: string;
  evidence: string | null;
  created_at: string;
}

export interface DecisionRow {
  kind: "CONFIRMED" | "RECORDED";
  id: string;
  content: string;
  status: string;
  evidence: string;
  timestamp: string;
  meeting_id: string | null;
  meeting_title: string | null;
  meeting_date: string | null;
  project: ProjectBrief | null;
  previous: string | null;
  replaced_by: string | null;
  certainty?: "CONFIRMED" | "PROPOSED" | "DEFERRED" | "UNKNOWN" | null;
  certainty_by?: string | null;
  thread_id?: string | null;
  thread_state?: "CONFIRMED" | "CONFLICT" | "UNSETTLED" | "PROPOSED" | "DEFERRED" | null;
}

export interface IssueRow {
  kind: "CONFIRMED" | "OPEN_ISSUE" | "NEXT_CHECK";
  id: string;
  content: string;
  status: string;
  severity: string | null;
  meeting_id: string | null;
  meeting_title: string | null;
  meeting_date: string | null;
  project: ProjectBrief | null;
}

export interface TaskTimeline {
  task_id: string;
  chain: {
    id: string;
    task: string;
    assignee: string;
    deadline: string;
    due_date: string | null;
    status: string;
    meeting_id: string;
    meeting_title: string;
    meeting_date: string;
    timestamp: string;
    current: boolean;
  }[];
  mentions: {
    action_item_id: string;
    meeting_id: string;
    meeting_title: string;
    meeting_date: string | null;
    kind: string;
    status_text: string | null;
    evidence: string | null;
    timestamp: string | null;
  }[];
  history: { action_item_id: string; field: string; old_value: string | null; new_value: string | null; changed_by: string; source: string; evidence: string | null; created_at: string }[];
  findings: { id: string; meeting_id: string; finding_type: string; aspect: string; subject: string; before: string | null; after: string | null; note: string | null; review_status: string }[];
  meetings_mentioned: number;
  completed: boolean;
}
