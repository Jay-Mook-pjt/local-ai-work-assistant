export type RiskType =
  | "REPEATED_ISSUE"
  | "REPEATED_RESCHEDULE"
  | "LONG_OPEN"
  | "NO_ASSIGNEE"
  | "LONG_UNDECIDED"
  | "REPEATED_DELAY"
  | "CONFLICTING_REQUIREMENT"
  | "SCHEDULE_DELAY"
  | "DELIVERABLE_OVERDUE"
  | "DELIVERABLE_MISSING"
  | "TRACE_GAP";
export type RiskLevel = "LOW" | "MEDIUM" | "HIGH" | "UNDETERMINED";
export type OverallLevel = RiskLevel | "NONE";
export type RiskStatus = "OPEN" | "DISMISSED" | "GONE";

export interface RiskEvidence {
  meeting_id: string | null;
  meeting_title: string | null;
  date: string | null;
  text: string;
  timestamp: string | null;
}

export interface RiskSignal {
  id: string;
  signal_type: RiskType;
  type_label: string;
  level: RiskLevel;
  level_label: string;
  status: RiskStatus;
  target_type: "TASK" | "ISSUE" | "DECISION" | "WBS" | "DELIV" | "DELIV_TYPE" | "REQ" | null;
  target_ref: string | null;
  subject: string;
  summary: string;
  value: number;
  unit: string;
  measure: string;
  threshold: { low?: number; medium?: number; high?: number };
  undetermined_reason: string | null;
  link: string | null;
  metrics: Record<string, unknown>;
  evidence: RiskEvidence[];
  first_seen: string;
  last_seen: string;
}

export interface RiskSummary {
  text: string;
  refs: string[];
  model: string;
  created_at: string;
  stale: boolean;
}

export interface RiskJob {
  id: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  progress: number;
  message: string | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface RiskList {
  project_id: string;
  today: string;
  judged: boolean;
  meetings_held: number;
  min_meetings: number;
  overall: { level: OverallLevel; label: string; reason: string; counts: Record<string, number> };
  signals: RiskSignal[];
  counts: Partial<Record<RiskType, number>>;
  dismissed: number;
  summary: RiskSummary | null;
  summary_job: RiskJob | null;
}

export interface RiskLevelSetting {
  enabled: boolean;
  low: number;
  medium: number;
  high: number;
}

export type RiskThresholdValues = { min_meetings: number } & Record<RiskType, RiskLevelSetting>;

export interface RiskThresholds {
  values: RiskThresholdValues;
  defaults: RiskThresholdValues;
  labels: Record<RiskType, string>;
  units: Record<RiskType, string>;
  measures: Record<RiskType, string>;
}
