export interface ChatSession {
  id: string;
  project_id: string | null;
  project_name: string | null;
  title: string;
  created_at: string;
  updated_at: string;
  /** Role-based workspace PHASE 5: a conversation started from a work item's AI panel */
  context_type?: "WBS" | "TASK" | "DEFECT" | "TEST" | null;
  context_id?: string | null;
}

export type SourceLink =
  | { type: "meeting"; meeting_id: string; ts?: string }
  | { type: "task"; task_id: string; meeting_id: string }
  | { type: "document"; document_id: string; chunk_id: string }
  | { type: "project"; project_id: string; tab?: string }
  | { type: "work"; kind: "WBS" | "TASK" | "DEFECT" | "TEST"; id: string }
  | { type: "report"; report_id: string }
  | Record<string, never>;

export interface ChatSource {
  ref: string;
  kind: string;
  project_id: string;
  project_name: string;
  title: string;
  text: string;
  date: string | null;
  link: SourceLink;
  cited?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "PENDING" | "DONE" | "FAILED";
  /** AI = local LLM · RECORDS = records listed without AI · RULE = fixed reply */
  mode: "AI" | "RECORDS" | "RULE" | null;
  intent: string | null;
  scope: {
    how?: string;
    projects?: { id: string; name: string; code: string }[];
    period?: { start: string | null; end: string | null; label: string; last_meeting: boolean };
  } | null;
  sources: ChatSource[] | null;
  general_knowledge: string | null;
  insufficient: boolean;
  notes: string[] | null;
  llm_model: string | null;
  seconds: number | null;
  created_at: string;
  finished_at: string | null;
}

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[];
}
