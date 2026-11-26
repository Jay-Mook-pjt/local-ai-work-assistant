import { request } from "@/services/api";
import type { DecisionRow, IssueRow, Task, TaskFilters, TaskHistory, TaskTimeline, TaskUpdate } from "@/types/task";

const enc = encodeURIComponent;

function qs(params: Record<string, string | boolean | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "" && v !== false) p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listTasks = (f: TaskFilters = {}) => request<Task[]>(`/api/tasks${qs({ ...f })}`);
export const listAssignees = (project?: string) => request<string[]>(`/api/tasks/assignees${qs({ project })}`);
export const updateTask = (id: string, body: TaskUpdate) => request<Task>(`/api/tasks/${enc(id)}`, { method: "PATCH", json: body });
export const taskHistory = (id: string) => request<TaskHistory[]>(`/api/tasks/${enc(id)}/history`);
export const taskTimeline = (id: string) => request<TaskTimeline>(`/api/tasks/${enc(id)}/timeline`);

export interface RecordFilters {
  project?: string;
  q?: string;
  from?: string;
  to?: string;
  kind?: string;
  status?: string;
}
export const listDecisions = (f: RecordFilters = {}) => request<DecisionRow[]>(`/api/decisions${qs({ ...f })}`);
export const listIssues = (f: RecordFilters = {}) => request<IssueRow[]>(`/api/issues${qs({ ...f })}`);
