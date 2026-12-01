// Role-based workspace PHASE 3: GET /api/workspace/{developer,qa,pl} (backend services/workspace_view.py).

export type ProjectBrief = { id: string; code: string; name: string };
export type Attention = { text: string; tone: "danger" | "warning" | "info"; href: string };

export type WorkKind = "WBS" | "DEFECT" | "TASK" | "TEST";
export type BoardColumn = "TODO" | "IN_PROGRESS" | "REVIEW" | "DONE";
/** A status change the user may make here; `note` = the existing API requires a note (defect: 조치 완료). */
export type WorkMove = { to: string; label: string; note?: boolean };

export type WorkItem = {
  kind: WorkKind;
  id: string;
  title: string;
  project_id: string | null;
  project_code: string;
  status: string;
  status_label: string | null;
  due: string | null;
  overdue: boolean;
  href: string;
  progress?: number;
  severity?: string;
  severity_label?: string;
  /** meeting task matched by the assignee's name (not yet linked to an account) */
  by_name?: boolean;
  // PHASE 4 (my-work)
  start?: string | null;
  priority?: string | null;
  column: BoardColumn;
  moves: WorkMove[];
};

export type MyWork = { today: string; projects: ProjectBrief[]; items: WorkItem[] };

export type ScheduleEntry = { date: string; kind: WorkKind | "MILESTONE" | "PROJECT_END" | "MEETING"; title: string; project_code: string; href: string; overdue: boolean; status_label: string | null };
export type MySchedule = { today: string; end: string; projects: ProjectBrief[]; overdue: ScheduleEntry[]; entries: ScheduleEntry[] };
export type Activity = { at: string | null; what: string; project_code: string; new: string };

export type DevView = {
  today: string;
  projects: ProjectBrief[];
  metrics: { today: number; in_progress: number; due_week: number; overdue: number; defects: number; reviews: number; total: number };
  items: WorkItem[];
  reviews: { id: string; title: string; project_code: string; due: string | null; role: string; href: string }[];
  requirement_changes: { id: string; code: string; title: string; project_code: string; version: number; changed_at: string | null; via: string[]; href: string }[];
  decisions: { id: string; text: string; date: string | null; project_code: string; href: string }[];
  attention: Attention[];
  activity: Activity[];
};

export type RunCounts = { PASS: number; FAIL: number; BLOCKED: number; NOT_RUN: number; total: number };

export type QaView = {
  today: string;
  projects: ProjectBrief[];
  runs_are_mine: boolean;
  metrics: { runs: number; not_run: number; pass_rate: number | null; failed: number; retest: number; coverage: number | null; requirements_counted: number };
  runs: { id: string; name: string; project_code: string; status: string; status_label: string; mine: boolean; counts: RunCounts; planned_end: string | null; pass_rate: number | null; executed_rate: number | null; href: string }[];
  retest: { id: string; title: string; project_code: string; severity: string; severity_label: string; resolved_at: string | null; href: string }[];
  uncovered: { id: string; code: string; title: string; project_code: string; href: string }[];
  uncovered_total: number;
};

export type PlView = {
  today: string;
  projects: ProjectBrief[];
  metrics: { progress: number | null; overdue: number; unassigned: number; reviews: number; defects: number; critical: number; due_week: number; wbs_total: number };
  team: { user_id: string; name: string; roles: string[]; projects: string[]; open: number; in_progress: number; due_week: number; overdue: number; defects: number }[];
  schedule: { id: string; title: string; project_code: string; planned_end: string; progress: number; status_label: string; assignee: string | null; overdue: boolean; href: string }[];
  issues: { id: string; title: string; project_code: string; severity: string; severity_label: string; status_label: string; assignee: string | null; href: string }[];
  reviews: { id: string; title: string; project_code: string; reviewer: string | null; approver: string | null; href: string }[];
  tests: { id: string; name: string; project_code: string; counts: RunCounts; pass_rate: number | null; href: string }[];
};
