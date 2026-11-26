import { request } from "@/services/api";
import type { Access, Member, OrgHistory, Phase, PhaseInput, PhaseList, Portfolio, ProjectRole, ProjectState, UserBrief } from "@/types/si";

const enc = encodeURIComponent;
const base = (pid: string) => `/api/projects/${enc(pid)}`;

export const getPortfolio = (includeArchived = false) => request<Portfolio>(`/api/portfolio${includeArchived ? "?include_archived=true" : ""}`);
export const getAccess = (projectId?: string) => request<Access>(`/api/me/access${projectId ? `?project_id=${enc(projectId)}` : ""}`);
export const listUsers = () => request<UserBrief[]>("/api/users");

export const listMembers = (pid: string, includeLeft = false) => request<Member[]>(`${base(pid)}/members${includeLeft ? "?include_left=true" : ""}`);
export const addMember = (pid: string, body: { user_id: string; project_role: ProjectRole; responsibility?: string | null }) =>
  request<Member>(`${base(pid)}/members`, { method: "POST", json: body });
export const updateMember = (pid: string, id: string, body: { project_role?: ProjectRole; responsibility?: string | null }) =>
  request<Member>(`${base(pid)}/members/${enc(id)}`, { method: "PATCH", json: body });
export const removeMember = (pid: string, id: string) => request<Member>(`${base(pid)}/members/${enc(id)}`, { method: "DELETE" });

export const listPhases = (pid: string) => request<PhaseList>(`${base(pid)}/phases`);
export const addPhase = (pid: string, body: PhaseInput & { name: string }) => request<Phase>(`${base(pid)}/phases`, { method: "POST", json: body });
export const applyPhaseTemplate = (pid: string) => request<{ phases: Phase[] }>(`${base(pid)}/phases/template`, { method: "POST" });
export const updatePhase = (pid: string, id: string, body: PhaseInput) => request<Phase>(`${base(pid)}/phases/${enc(id)}`, { method: "PATCH", json: body });
export const deletePhase = (pid: string, id: string) => request<void>(`${base(pid)}/phases/${enc(id)}`, { method: "DELETE" });

export const closeProject = (pid: string, note: string) => request<ProjectState>(`${base(pid)}/close`, { method: "POST", json: { note } });
export const reopenProject = (pid: string) => request<ProjectState>(`${base(pid)}/reopen`, { method: "POST" });
export const getOrgHistory = (pid: string) => request<OrgHistory[]>(`${base(pid)}/org-history`);
