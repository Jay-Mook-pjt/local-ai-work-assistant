export type Certainty = "CONFIRMED" | "PROPOSED" | "DEFERRED" | "UNKNOWN";
export type ThreadState = "CONFIRMED" | "CONFLICT" | "UNSETTLED" | "PROPOSED" | "DEFERRED";

export interface ThreadItem {
  id: string;
  source_ref: string;
  meeting_id: string | null;
  meeting_title: string | null;
  meeting_date: string | null;
  content: string;
  evidence: string | null;
  timestamp: string | null;
  certainty: Certainty;
  certainty_label: string;
  certainty_by: "RULE" | "APPROVED" | "USER" | "AI";
  certainty_why: string | null;
  values: Record<string, string[]>;
  is_current: boolean;
}

export interface ThreadEvent {
  kind: "CHANGE" | "CONFLICT";
  from_ref: string;
  to_ref: string;
  from_: string | null;
  to: string;
  what: string[];
  reason: string;
  meeting_id: string | null;
  meeting_date: string | null;
}

export interface DecisionThread {
  id: string;
  project_id: string;
  topic: string;
  state: ThreadState;
  state_label: string;
  change_count: number;
  item_count: number;
  first_date: string | null;
  latest_date: string | null;
  current: string | null;
  needs: string[];
  events: ThreadEvent[];
  items: ThreadItem[];
  updated_at: string;
}

export interface ThreadList {
  threads: DecisionThread[];
  counts: Partial<Record<ThreadState, number>>;
  pending_ai: number;
}
