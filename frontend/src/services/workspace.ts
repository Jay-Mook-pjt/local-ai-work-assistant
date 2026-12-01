import { request } from "@/services/api";
import type { DevView, MySchedule, MyWork, PlView, QaView, WorkItem } from "@/types/workspace";

const q = (project?: string | null) => (project ? `?project=${encodeURIComponent(project)}` : "");

export const getDeveloperView = (project?: string | null) => request<DevView>(`/api/workspace/developer${q(project)}`);
export const getQaView = (project?: string | null) => request<QaView>(`/api/workspace/qa${q(project)}`);
export const getPlView = (project?: string | null) => request<PlView>(`/api/workspace/pl${q(project)}`);

export const getMyWork = (project?: string | null, includeDone = false) =>
  request<MyWork>(`/api/workspace/my-work${q(project)}${includeDone ? `${project ? "&" : "?"}include_done=true` : ""}`);
export const getMySchedule = (project?: string | null) => request<MySchedule>(`/api/workspace/my-schedule${q(project)}`);

/** Status change through the record's own API (the backend checks the permission again). */
export function moveItem(item: WorkItem, to: string, note?: string): Promise<unknown> {
  const id = encodeURIComponent(item.id);
  if (item.kind === "WBS") return request(`/api/wbs/${id}`, { method: "PATCH", json: { status: to } });
  if (item.kind === "TASK") return request(`/api/tasks/${id}`, { method: "PATCH", json: { status: to } });
  if (item.kind === "DEFECT") return request(`/api/defects/${id}/transition`, { method: "POST", json: { to, note: note || null } });
  return Promise.reject(new Error("이 항목은 여기서 상태를 바꿀 수 없습니다."));
}
