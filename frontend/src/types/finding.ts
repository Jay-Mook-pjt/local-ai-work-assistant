export const FINDING_TYPES = ["NEW", "CONTINUED", "COMPLETED", "DELAYED", "CHANGED", "CONFLICT", "NEEDS_CONFIRMATION"] as const;
export type FindingType = (typeof FINDING_TYPES)[number];
export type FindingAspect = "STATUS" | "CONTENT" | "ASSIGNEE" | "SCHEDULE" | "MENTION" | "REQUIREMENT";

export interface Finding {
  id: string;
  project_id: string | null;
  meeting_id: string;
  meeting_title: string | null;
  meeting_date: string | null;
  finding_type: FindingType;
  type_label: string;
  aspect: FindingAspect;
  aspect_label: string;
  target_type: "TASK" | "DECISION" | "ISSUE";
  target_ref: string | null;
  ref_meeting_id: string | null;
  ref_meeting_title: string | null;
  ref_meeting_date: string | null;
  subject: string;
  before: string | null;
  after: string | null;
  evidence: string | null;
  timestamp: string | null;
  origin: "ANALYSIS" | "RULE" | "MIGRATED";
  origin_label: string;
  review_status: "INFO" | "PROPOSED" | "APPLIED" | "REJECTED";
  note: string | null;
  active: boolean;
  updated_at: string;
}

export interface FindingList {
  items: Finding[];
  counts: Partial<Record<FindingType, number>>;
  total: number;
}

export interface FindingFilter {
  type?: FindingType;
  aspect?: FindingAspect;
  target?: "TASK" | "DECISION" | "ISSUE";
  q?: string;
}
