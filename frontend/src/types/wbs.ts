// SI-D: WBS & schedule. Mirrors backend/app/services/si/wbs.py (view) and app/api/si_wbs.py.
export type WbsKind = "TASK" | "MILESTONE";
export type WbsStatus = "NOT_STARTED" | "IN_PROGRESS" | "DONE" | "ON_HOLD" | "CANCELLED";
export type DepType = "FS" | "SS" | "FF" | "SF";
export type DelayKind = "OVERDUE" | "BEHIND" | "LATE_START" | "CHAIN" | "CHILD";

export interface WbsDelay {
  kind: DelayKind;
  days: number;
  label: string;
  gap?: number;
  by?: string;
}

export interface WbsLinkRef {
  id: string;
  item_id: string;
  code: string;
  title: string;
  type: DepType;
  lag_days: number;
}

export interface WbsItem {
  id: string;
  parent_id: string | null;
  code: string;
  depth: number;
  seq: number;
  title: string;
  description: string | null;
  kind: WbsKind;
  is_summary: boolean;
  phase_id: string | null;
  assignee_user_id: string | null;
  assignee: string | null;
  assignee_name: string | null;
  planned_start: string | null;
  planned_end: string | null;
  actual_start: string | null;
  actual_end: string | null;
  baseline_start: string | null;
  baseline_end: string | null;
  baseline_variance_days: number | null;
  planned_days: number | null;
  progress: number;
  status: WbsStatus;
  status_label: string;
  weight: number | null;
  effective_weight: number;
  expected_start: string | null;
  expected_end: string | null;
  forecast_slip_days: number | null;
  delay: WbsDelay | null;
  predecessors: WbsLinkRef[];
  successors: WbsLinkRef[];
  task_count: number;
  updated_at: string;
}

export interface WbsDependency {
  id: string;
  predecessor_id: string;
  successor_id: string;
  type: DepType;
  lag_days: number;
}

export interface WbsView {
  project_id: string;
  today: string;
  items: WbsItem[];
  summary: {
    items: number;
    leaves: number;
    tasks: number;
    milestones: number;
    done: number;
    progress: number | null;
    overdue: number;
    behind: number;
    late_start: number;
    chain: number;
    planned_start: string | null;
    planned_end: string | null;
    expected_end: string | null;
    project_end: string | null;
    project_slip_days: number;
    baseline_set: boolean;
    upcoming_milestones: { id: string; code: string; title: string; date: string }[];
    pending_baseline: { id: string; title: string; requested_by: string; created_at: string; count: number } | null;
  };
  dependencies: WbsDependency[];
}

export interface WbsInput {
  title?: string;
  description?: string | null;
  kind?: WbsKind;
  assignee_user_id?: string | null;
  assignee_name?: string | null;
  phase_id?: string | null;
  planned_start?: string | null;
  planned_end?: string | null;
  actual_start?: string | null;
  actual_end?: string | null;
  progress?: number;
  status?: WbsStatus;
  weight?: number | null;
  parent_id?: string | null;
  position?: number | null;
}

export interface LinkedTask {
  id: string;
  task: string;
  assignee: string;
  status: string;
  due_date: string | null;
  deadline: string;
  meeting_id: string;
  meeting_title: string;
  meeting_date: string;
}

export interface WbsHistory {
  id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  changed_by: string;
  source: string;
  at: string;
}

export interface BaselineDiff {
  items: Record<string, { code: string; title: string; old_start: string | null; old_end: string | null; start: string | null; end: string | null }>;
}
