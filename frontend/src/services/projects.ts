// Project data access (PHASE 8). Every detail call is scoped to one project by the backend.
import { request } from "@/services/api";
import type { Meeting } from "@/types/meeting";
import type {
  HistoryContext,
  MemoryApplyItem,
  MemoryProposals,
  HistorySearchInput,
  Project,
  ProjectActionItem,
  ProjectDecisions,
  ProjectDeletePreview,
  ProjectExport,
  ProjectFilters,
  ProjectInput,
  ProjectIssues,
  ProjectMemory,
} from "@/types/project";

const enc = encodeURIComponent;

export function listProjects(filters: ProjectFilters = {}): Promise<Project[]> {
  const p = new URLSearchParams();
  if (filters.q?.trim()) p.set("q", filters.q.trim());
  if (filters.status === "ALL") p.set("include_archived", "true");
  else if (filters.status && filters.status !== "ACTIVE") p.set("status", filters.status);
  const qs = p.toString();
  return request<Project[]>(`/api/projects${qs ? `?${qs}` : ""}`);
}

export const getProject = (id: string) => request<Project>(`/api/projects/${enc(id)}`);
export const createProject = (input: ProjectInput) => request<Project>("/api/projects", { method: "POST", json: input });
export const updateProject = (id: string, input: ProjectInput) => request<Project>(`/api/projects/${enc(id)}`, { method: "PUT", json: input });
export const getDeletePreview = (id: string) => request<ProjectDeletePreview>(`/api/projects/${enc(id)}/delete-preview`);
/** Meetings are kept and only unlinked; the backend refuses unless confirmCode equals the project code. */
export const deleteProject = (id: string, confirmCode: string) =>
  request<{ deleted: boolean; meetings_unlinked: number }>(`/api/projects/${enc(id)}?confirm_code=${enc(confirmCode)}`, { method: "DELETE" });

export const listProjectMeetings = (id: string) => request<Meeting[]>(`/api/projects/${enc(id)}/meetings`);
export const listProjectActionItems = (id: string) => request<ProjectActionItem[]>(`/api/projects/${enc(id)}/action-items`);
export const getProjectDecisions = (id: string) => request<ProjectDecisions>(`/api/projects/${enc(id)}/decisions`);
export const getProjectIssues = (id: string) => request<ProjectIssues>(`/api/projects/${enc(id)}/issues`);
export const listProjectMemory = (id: string) => request<ProjectMemory[]>(`/api/projects/${enc(id)}/memory`);

/** Earlier meetings of this project related to the given agenda (read-only, project-scoped). */
export const searchProjectHistory = (id: string, input: HistorySearchInput) =>
  request<HistoryContext>(`/api/projects/${enc(id)}/history-search`, { method: "POST", json: input });
export const getMeetingHistory = (meetingId: string) => request<HistoryContext | null>(`/api/meetings/${enc(meetingId)}/history`);

/** What this meeting's minutes would add to the project (nothing is saved until applied). */
export const getMemoryProposals = (meetingId: string) => request<MemoryProposals>(`/api/meetings/${enc(meetingId)}/memory-proposals`);
export const applyMemoryProposals = (meetingId: string, items: MemoryApplyItem[]) =>
  request<MemoryProposals>(`/api/meetings/${enc(meetingId)}/memory-proposals`, { method: "POST", json: { items } });
export const revokeMemoryRecord = (meetingId: string, recordId: string) =>
  request<MemoryProposals>(`/api/meetings/${enc(meetingId)}/memory-records/${enc(recordId)}`, { method: "DELETE" });
export const listProjectExports = (id: string) => request<ProjectExport[]>(`/api/projects/${enc(id)}/exports`);
