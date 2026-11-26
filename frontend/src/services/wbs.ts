import { request } from "@/services/api";
import type { BaselineDiff, DepType, LinkedTask, WbsHistory, WbsInput, WbsView } from "@/types/wbs";

const enc = encodeURIComponent;

export const getWbs = (pid: string) => request<WbsView>(`/api/projects/${enc(pid)}/wbs`);
export const createWbs = (pid: string, body: WbsInput & { title: string }) => request<{ id: string }>(`/api/projects/${enc(pid)}/wbs`, { method: "POST", json: body });
export const updateWbs = (id: string, body: WbsInput) => request<{ id: string }>(`/api/wbs/${enc(id)}`, { method: "PATCH", json: body });
export const deleteWbs = (id: string) => request<void>(`/api/wbs/${enc(id)}`, { method: "DELETE" });
export const moveWbs = (id: string, parent_id: string | null, position: number | null) =>
  request<{ id: string }>(`/api/wbs/${enc(id)}/move`, { method: "POST", json: { parent_id, position } });
export const wbsHistory = (id: string) => request<WbsHistory[]>(`/api/wbs/${enc(id)}/history`);
export const addDependency = (pid: string, body: { predecessor_id: string; successor_id: string; type: DepType; lag_days: number }) =>
  request<{ id: string }>(`/api/projects/${enc(pid)}/wbs-dependencies`, { method: "POST", json: body });
export const deleteDependency = (id: string) => request<void>(`/api/wbs-dependencies/${enc(id)}`, { method: "DELETE" });
export const wbsTasks = (id: string) => request<LinkedTask[]>(`/api/wbs/${enc(id)}/tasks`);
export const linkTask = (id: string, taskId: string) => request<unknown>(`/api/wbs/${enc(id)}/tasks/${enc(taskId)}`, { method: "POST" });
export const unlinkTask = (id: string, taskId: string) => request<void>(`/api/wbs/${enc(id)}/tasks/${enc(taskId)}`, { method: "DELETE" });
export const setBaseline = (pid: string) =>
  request<{ mode: "SET" | "REQUESTED"; count: number; approval_id?: string }>(`/api/projects/${enc(pid)}/wbs/baseline`, { method: "POST" });
export const baselineDiff = (pid: string) => request<BaselineDiff>(`/api/projects/${enc(pid)}/wbs/baseline-diff`);
export const decideApproval = (id: string, approve: boolean, note?: string) =>
  request<{ status: string }>(`/api/approvals/${enc(id)}/${approve ? "approve" : "reject"}`, { method: "POST", json: { note: note || null } });
