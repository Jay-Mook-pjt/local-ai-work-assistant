import { request } from "@/services/api";
import type { PendingStep, WorkflowDefinition, WorkflowExecution, WorkflowExecutionDetail } from "@/types/workflow";

const enc = encodeURIComponent;

export const listWorkflows = () => request<WorkflowDefinition[]>("/api/workflows");
export const runWorkflow = (name: string, params: { meeting_id?: string; project_id?: string; period_start?: string; period_end?: string }) =>
  request<WorkflowExecutionDetail>(`/api/workflows/${enc(name)}/run`, { method: "POST", json: params });
export const listExecutions = (status?: string) => request<WorkflowExecution[]>(`/api/workflow-executions${status ? `?status=${enc(status)}` : ""}`);
export const getExecution = (id: string) => request<WorkflowExecutionDetail>(`/api/workflow-executions/${enc(id)}`);
export const pendingSteps = () => request<PendingStep[]>("/api/workflow-approvals");
export const decideStep = (id: string, step: string, decision: "approve" | "reject" | "skip", note?: string) =>
  request<WorkflowExecutionDetail>(`/api/workflow-executions/${enc(id)}/steps/${enc(step)}/${decision}`, { method: "POST", json: { note: note || null } });
export const retryExecution = (id: string) => request<WorkflowExecutionDetail>(`/api/workflow-executions/${enc(id)}/retry`, { method: "POST" });
export const refreshExecution = (id: string) => request<WorkflowExecutionDetail>(`/api/workflow-executions/${enc(id)}/refresh`, { method: "POST" });
export const cancelExecution = (id: string) => request<WorkflowExecutionDetail>(`/api/workflow-executions/${enc(id)}/cancel`, { method: "POST" });
