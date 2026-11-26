export type StepKind = "AUTO" | "WAIT" | "APPROVAL" | "USER";
export type StepStatus = "PENDING" | "RUNNING" | "WAITING" | "DONE" | "FAILED" | "SKIPPED" | "REJECTED";
export type ExecutionStatus = "RUNNING" | "WAITING" | "COMPLETED" | "FAILED" | "REJECTED" | "CANCELLED";

export interface WorkflowDefinition {
  name: string;
  label: string;
  description: string;
  target: "meeting" | "project";
  steps: { name: string; label: string; kind: StepKind; guide: string; skippable: boolean }[];
}

export interface WorkflowStep {
  name: string;
  label: string;
  kind: StepKind;
  status: StepStatus;
  attempt: number;
  message: string | null;
  error: string | null;
  guide: string;
  link: string | null;
  skippable: boolean;
  decided_by: string | null;
  decision_note: string | null;
  started_at: string | null;
  finished_at: string | null;
  substeps: { name: string; status: string; error: string | null }[];
}

export interface WorkflowExecution {
  id: string;
  workflow: string;
  label: string;
  status: ExecutionStatus;
  current_step: string | null;
  current_label: string | null;
  target_type: string | null;
  target_id: string | null;
  target_title: string | null;
  project_id: string | null;
  project_name: string | null;
  params: Record<string, string>;
  context: Record<string, string>;
  error: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface WorkflowExecutionDetail extends WorkflowExecution {
  steps: WorkflowStep[];
}

export interface PendingStep {
  execution_id: string;
  workflow_label: string;
  target_title: string | null;
  step: WorkflowStep;
}
