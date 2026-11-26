// SI-H: AI suggestions. Mirrors backend/app/api/si_req.py (meeting candidates, AI job) and portfolio common issues.
export interface AiJob {
  id: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";
  progress: number;
  message: string | null;
  error: string | null;
  result: Record<string, unknown> | null;
  created_at: string;
}

export interface Candidate {
  id: string;
  kind: "REQ_CANDIDATE" | "CR_CANDIDATE";
  kind_label: string;
  status: "PENDING" | "APPROVED" | "REJECTED" | "STALE";
  proposed: Record<string, unknown> & { title: string; source_ref?: { timestamp: string; quote: string } };
  evidence: { quote: string; timestamp: string; similar_to: string | null; model: string } | null;
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  created: { id: string; code: string; title: string | null } | null;
}

export interface MeetingCandidates {
  meeting_id: string;
  project_id: string;
  candidates: Candidate[];
  job: AiJob | null;
  can: { run: boolean; decide_requirement: boolean; decide_change: boolean };
}

export interface CommonIssues {
  today: string;
  projects_compared: number;
  groups: {
    topic: string;
    project_count: number;
    projects: { id: string; code: string; name: string }[];
    items: { project_id: string; project_code: string; project_name: string; content: string; severity: string | null; meeting_id: string | null; meeting_date: string | null; kind: string }[];
  }[];
  note: string;
}
