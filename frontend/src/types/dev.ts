// Role-based workspace PHASE 6: development support and the project's technical environment (backend api/dev.py).
import type { ChatMessage } from "@/types/chat";

export type DevMode = "CODE_DRAFT" | "CODE_REVIEW" | "ERROR_LOG" | "TEST_CASES" | "SIMILAR";

export type TechEnvFields = {
  language: string | null;
  version: string | null;
  framework: string | null;
  runtime: string | null;
  database: string | null;
  os: string | null;
  platform: string | null;
  network: string | null;
  conventions: string | null;
};

export type TechEnv = TechEnvFields & {
  project_id: string;
  approved_libraries: string[];
  updated_by: string | null;
  updated_at: string | null;
  empty: boolean;
  labels: Record<keyof TechEnvFields, string>;
  can_edit: boolean;
};

export type DevAsk = { project_id: string; mode: DevMode; request: string; material: string; work_kind?: string | null; work_id?: string | null };
export type DevAskResult = { session_id: string; masked: number; question: ChatMessage; answer: ChatMessage };
export type DevHistoryItem = { session_id: string; title: string; project_id: string | null; mode: DevMode | null; mode_label: string | null; status: string | null; created_at: string };
