// SI-C: portfolio, project organisation, access. Mirrors backend/app/api/si_projects.py.
import type { OverallLevel } from "@/types/risk";
import type { ProjectStatus } from "@/types/project";

export type SystemRole = "ADMIN" | "PM" | "PL" | "MEMBER";
export type ProjectRole = "PM" | "PL" | "DEVELOPER" | "MEMBER" | "TESTER";
/** Role-based workspace (backend access.WORKSPACE_OF): which workspace a project role opens. */
export type Workspace = "PM" | "PL" | "DEV" | "QA" | "MEMBER";
export type PhaseStatus = "PLANNED" | "IN_PROGRESS" | "DONE";
export type Permission =
  | "project.view"
  | "project.edit"
  | "project.members"
  | "project.close"
  | "project.delete"
  | "link.create"
  | "link.delete"
  | "link.decide"
  | "wbs.edit"
  | "wbs.progress"
  | "wbs.baseline"
  | "req.edit"
  | "req.approve"
  | "req.rollback"
  | "cr.create"
  | "cr.edit"
  | "cr.impact"
  | "cr.approve"
  | "deliv.edit"
  | "deliv.upload"
  | "deliv.approve"
  | "test.manage"
  | "test.record"
  | "defect.manage"
  | "report.template"
  // SI-K
  | "meeting.create"
  | "meeting.edit"
  | "meeting.delete"
  | "memory.decide"
  | "task.edit"
  | "doc.upload"
  | "doc.delete"
  | "report.create"
  | "report.finalize"
  | "mail.send"
  | "contact.manage"
  | "intel.manage"
  | "briefing.create"
  | "workflow.run"
  // role-based workspace PHASE 1
  | "ai.context"
  | "techenv.edit"
  | "knowledge.verify"
  | "worklog.write"
  | "myreport.create";

export interface Access {
  user_id: string;
  username: string;
  system_role: SystemRole;
  role_label: string;
  can_create_project: boolean;
  is_admin?: boolean; // SI-K
  display_name?: string | null;
  project_id?: string;
  project_role?: ProjectRole | null;
  permissions?: Permission[];
  /** Role-based workspace PHASE 1: the user's active projects and roles, and the workspace opened by default. */
  projects?: { project_id: string; project_code: string; name: string; project_role: ProjectRole; role_label: string; workspace: Workspace }[];
  workspace?: Workspace;
  /** With ?project_id: the workspace of the user's role there (null when not a member and not ADMIN). */
  project_workspace?: Workspace | null;
  /** Conversational assistant PHASE 1: permissions the user holds in at least one project (ADMIN: all) */
  permissions_any?: Permission[];
}

export interface UserBrief {
  id: string;
  username: string;
  display_name: string;
  system_role: SystemRole;
}

export interface Member {
  id: string;
  project_id: string;
  user_id: string;
  username: string | null;
  display_name: string | null;
  project_role: ProjectRole;
  role_label: string;
  responsibility: string | null;
  joined_at: string;
  left_at: string | null;
  active: boolean;
}

export interface Phase {
  id: string;
  project_id: string;
  name: string;
  seq: number;
  status: PhaseStatus;
  planned_start: string | null;
  planned_end: string | null;
  actual_start: string | null;
  actual_end: string | null;
}

export interface PhaseList {
  phases: Phase[];
  current_phase_id: string | null;
  template: string[];
}

export type PhaseInput = Partial<Omit<Phase, "id" | "project_id">>;

export interface OrgHistory {
  id: string;
  target_type: "PROJECT" | "PROJECT_MEMBER" | "PROJECT_PHASE";
  target_id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  changed_by: string;
  source: string;
  at: string;
}

export interface ProjectState {
  id: string;
  status: ProjectStatus;
  closed_at: string | null;
  closing_note: string | null;
}

interface Brief {
  id: string;
  title: string;
  date: string;
}

export interface PortfolioRow {
  id: string;
  project_code: string;
  name: string;
  customer_name: string;
  status: ProjectStatus;
  start_date: string | null;
  end_date: string | null;
  closed_at: string | null;
  pm: string[];
  pl: string[];
  member_count: number;
  manager_text: string;
  phase: { current: string | null; total: number; done: number };
  period: { start: string; end: string; total_days: number; elapsed_days: number; remaining_days: number; elapsed_rate: number | null } | null;
  completion_rate: number | null;
  counted_tasks: number;
  completed_tasks: number;
  behind_schedule: boolean;
  tasks: { total: number; open: number; overdue: number; unassigned_open: number };
  meetings_held: number;
  latest_meeting: Brief | null;
  days_since_latest: number | null;
  next_meeting: Brief | null;
  risk: {
    overall: { level: OverallLevel; label: string; reason: string };
    open: number;
    top: { id: string; type_label: string; level: string; level_label: string; summary: string }[];
  };
  wbs: {
    progress: number | null;
    tasks: number;
    done: number;
    overdue: number;
    behind: number;
    chain: number;
    expected_end: string | null;
    project_slip_days: number;
    baseline_set: boolean;
  } | null;
  deliverables: { total: number; overdue: number; missing: number; required_done: number; required_total: number };
  trace: { requirements: number; counted: number; development_rate: number | null; no_development: number; proposed_links: number };
  quality: { coverage: number | null; pass_rate: number | null; counted: number; open_defects: number; critical_open: number; cases: number };
  issues: {
    open: number;
    repeated_unresolved: number;
    top: { id: string; kind: string; content: string; severity: string | null; meeting_id: string | null; meeting_date: string | null }[];
  };
}

export interface Portfolio {
  today: string;
  summary: {
    projects: number;
    active: number;
    completed: number;
    by_status: Record<ProjectStatus, number>;
    risk_high: number;
    risk_medium: number;
    behind_schedule: number;
    overdue_tasks: number;
    open_tasks: number;
    open_issues: number;
    avg_completion_rate: number | null;
    rated_projects: number;
  };
  projects: PortfolioRow[];
}
