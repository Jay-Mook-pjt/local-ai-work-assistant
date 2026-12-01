export interface ChatSession {
  id: string;
  project_id: string | null;
  project_name: string | null;
  title: string;
  created_at: string;
  updated_at: string;
  /** Role-based workspace PHASE 5: a conversation started from a work item's AI panel */
  context_type?: "WBS" | "TASK" | "DEFECT" | "TEST" | "DEV" | null;
  context_id?: string | null;
  /** the conversation's project is no longer visible to the user (its name is not sent) */
  project_hidden?: boolean;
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
  /** the record was deleted after the answer (its text stays, its link is gone) */
  gone?: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  status: "PENDING" | "DONE" | "FAILED" | "CANCELLED";
  /** AI = local LLM · RECORDS = records listed without AI · RULE = fixed reply */
  mode: "AI" | "RECORDS" | "RULE" | null;
  intent: string | null;
  scope: {
    how?: string;
    projects?: { id: string; name: string; code: string }[];
    period?: { start: string | null; end: string | null; label: string; last_meeting: boolean };
    /** PHASE 4: what the answer used from the conversation (rebuilt with the current permissions for every answer) */
    context?: ConversationContext;
  } | null;
  sources: ChatSource[] | null;
  general_knowledge: string | null;
  insufficient: boolean;
  notes: string[] | null;
  llm_model: string | null;
  seconds: number | null;
  created_at: string;
  finished_at: string | null;
  /** made from records of a project the user can no longer see: content, sources and scope are not sent */
  withheld_reason?: string | null;
  /** stored before sources were recorded: shown, but never used as follow-up context */
  provenance_unknown?: boolean;
  /** PHASE 2: where a PENDING answer is, when work started, which attempt, how many answers wait before it */
  stage?: AnswerStage | null;
  started_at?: string | null;
  attempt?: number | null;
  queue_ahead?: number | null;
  /** PHASE 3: a general explanation while the model writes it — a draft, replaced by the saved answer */
  partial?: string | null;
}

export type AnswerStage = "QUEUED" | "SEARCH" | "GENERATE" | "VERIFY";

export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[];
}

export interface ConversationContext {
  /** turns given in full · turns given as a one-line digest · turns left out (permissions, another project, unknown source) */
  recent: number;
  earlier: number;
  excluded: number;
  /** a follow-up that also searched with the subject of the turn before */
  follow_up: boolean;
  topic_from_before: string | null;
}
