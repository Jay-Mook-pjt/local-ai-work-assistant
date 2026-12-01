// Role-based workspace PHASE 5: one work item's screen. GET /api/work/{kind}/{id} (backend services/work_detail.py).
import type { TraceLinkItem, TraceObj } from "@/types/req";
import type { BoardColumn, WorkKind, WorkMove } from "@/types/workspace";

export type WorkLink = TraceLinkItem & { other: TraceObj & { href: string | null } };

export type LogKind = "COMMENT" | "WORK" | "CODE_REF";

export type TimelineEntry =
  | { type: "LOG"; id: string; at: string; kind: LogKind; kind_label: string; by: string; body: string; ref_path: string | null; mine: boolean }
  | { type: "CHANGE"; at: string; what: string; old: string; new: string; by: string; note: string | null };

export type WorkCase = { id: string; code: string; title: string; result: "PASS" | "FAIL" | "BLOCKED" | "NOT_RUN" | null; result_label: string; via: string[]; href: string };
export type WorkDefect = { id: string; code: string; title: string; status: string; status_label: string; severity: string; severity_label: string; open: boolean; via: string[]; href: string };

export type WorkDetail = {
  kind: WorkKind;
  kind_label: string;
  id: string;
  title: string;
  project: { id: string; code: string; name: string };
  status: string;
  status_label: string;
  column: BoardColumn;
  overdue: boolean;
  mine: boolean;
  assignee: string | null;
  assignee_user_id: string | null;
  by_name: boolean;
  priority: string | null;
  severity: string | null;
  severity_label: string | null;
  progress: number | null;
  start: string | null;
  due: string | null;
  description: string | null;
  facts: { label: string; value: string; href?: string }[];
  moves: WorkMove[];
  source_href: string;
  trace_type: "WBS" | "TASK" | "DEFECT" | null;
  links: WorkLink[];
  tests: { cases: WorkCase[]; defects: WorkDefect[]; counts: { PASS: number; FAIL: number; BLOCKED: number; NOT_RUN: number } };
  timeline: TimelineEntry[];
  can: { log: boolean; link: boolean; ai: boolean };
};

export type WorkAi = { session_id: string | null; allowed: boolean };
