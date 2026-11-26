import type { OverallLevel, RiskLevel } from "@/types/risk";

export type Basis = "RECORD" | "MINUTES" | "AI";
export interface MeetingRef {
  id: string;
  title: string;
  date: string;
}

export interface ProjectIntelligence {
  project: { id: string; code: string; name: string; status: string; start_date: string | null; end_date: string | null };
  today: string;
  basis: Record<string, Basis>;
  snapshot_cached: boolean;
  progress: {
    status: string;
    meetings_total: number;
    meetings_held: number;
    meetings_upcoming: number;
    first_meeting: MeetingRef | null;
    latest_meeting: MeetingRef | null;
    next_meeting: MeetingRef | null;
    days_since_latest: number | null;
    period: { start: string; end: string; total_days: number; elapsed_days: number; remaining_days: number; elapsed_rate: number | null } | null;
    completion_rate: number | null;
    completed: number;
    counted_tasks: number;
  };
  tasks: {
    total: number;
    completed: number;
    cancelled: number;
    open: number;
    overdue: number;
    unassigned_open: number;
    by_status: Record<string, number>;
    overdue_items: { id: string; task: string; assignee: string; due_date: string | null; deadline: string; meeting_id: string; meeting_date: string }[];
  };
  repeated_issues: { total: number; items: { subject: string; count: number; resolved: boolean; meetings: MeetingRef[]; latest_date: string }[] };
  decision_changes: {
    threads: number;
    states: Record<string, number>;
    changes: number;
    conflicts: number;
    items: { thread_id: string; topic: string; state: string; state_label: string; kind: "CHANGE" | "CONFLICT"; from: string | null; to: string; what: string[]; date: string; meeting_id: string | null }[];
  };
  schedule_changes: {
    total: number;
    unconfirmed: number;
    items: { task: string; task_id: string | null; before: string | null; after: string | null; date: string; meeting_id: string | null; kind: "CHANGED" | "NEEDS_CONFIRMATION" | "APPLIED"; source: string; source_label: string; by?: string }[];
  };
  risk: {
    overall: { level: OverallLevel; label: string; reason: string; counts: Record<string, number> };
    judged: boolean;
    open: number;
    top: { id: string; type_label: string; level: RiskLevel; level_label: string; subject: string; summary: string }[];
    summary: { text: string; model: string; created_at: string; stale: boolean } | null;
  };
  recent_meetings: { id: string; title: string; date: string; status: string; has_minutes: boolean; summary: string | null; tasks: number; decisions: number }[];
  next_checks: {
    from_meeting: MeetingRef | null;
    items: { text: string; basis: Basis; source_label: string; meeting_id: string | null; date: string | null; link: string }[];
    next_briefing: { id: string; status: string } | null;
  };
}
