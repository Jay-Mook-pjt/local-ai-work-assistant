import { request } from "@/services/api";
import type {
  ChangeRequest,
  ChangeRequestDetail,
  CrStatus,
  ImpactKind,
  LinksOf,
  ObjType,
  ReqStatus,
  Requirement,
  RequirementDetail,
  TraceObj,
  TraceRules,
} from "@/types/req";
import type { Integrity, Proposal, TraceGraph, TraceMatrix } from "@/types/trace";

const enc = encodeURIComponent;
const qs = (o: Record<string, string | undefined>) => {
  const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v) as [string, string][]).toString();
  return p ? `?${p}` : "";
};

export type ReqFilter = { status?: ReqStatus | ""; category?: string; q?: string };
export const listRequirements = (pid: string | null, f: ReqFilter = {}) =>
  request<Requirement[]>(`${pid ? `/api/projects/${enc(pid)}` : "/api"}/requirements${qs({ status: f.status || undefined, category: f.category || undefined, q: f.q || undefined })}`);
export const getRequirement = (id: string) => request<RequirementDetail>(`/api/requirements/${enc(id)}`);
export const createRequirement = (pid: string, body: Partial<Requirement> & { title: string }) =>
  request<Requirement>(`/api/projects/${enc(pid)}/requirements`, { method: "POST", json: body });
export const updateRequirement = (id: string, body: Partial<Requirement> & { change_reason?: string | null; change_request_id?: string | null }) =>
  request<Requirement>(`/api/requirements/${enc(id)}`, { method: "PATCH", json: body });
export const moveRequirement = (id: string, to: string, note?: string) => request<Requirement>(`/api/requirements/${enc(id)}/transition`, { method: "POST", json: { to, note: note || null } });
export const requestRequirementApproval = (id: string) => request<{ approval_id: string }>(`/api/requirements/${enc(id)}/request-approval`, { method: "POST" });
export const deleteRequirement = (id: string) => request<void>(`/api/requirements/${enc(id)}`, { method: "DELETE" });

export type CrFilter = { status?: CrStatus | ""; q?: string };
export const listChangeRequests = (pid: string | null, f: CrFilter = {}) =>
  request<ChangeRequest[]>(`${pid ? `/api/projects/${enc(pid)}` : "/api"}/change-requests${qs({ status: f.status || undefined, q: f.q || undefined })}`);
export const getChangeRequest = (id: string) => request<ChangeRequestDetail>(`/api/change-requests/${enc(id)}`);
export const createChangeRequest = (pid: string, body: Partial<ChangeRequest> & { title: string; targets: { type: ObjType; id: string; impact_kind?: ImpactKind }[] }) =>
  request<ChangeRequest>(`/api/projects/${enc(pid)}/change-requests`, { method: "POST", json: body });
export const updateChangeRequest = (id: string, body: Partial<ChangeRequest>) => request<ChangeRequest>(`/api/change-requests/${enc(id)}`, { method: "PATCH", json: body });
export const moveChangeRequest = (id: string, to: string, note?: string) =>
  request<ChangeRequest>(`/api/change-requests/${enc(id)}/transition`, { method: "POST", json: { to, note: note || null } });
export const analyseChangeRequest = (id: string) =>
  request<{ added: number; updated: number; superseded: number; proposed: number }>(`/api/change-requests/${enc(id)}/analyze`, { method: "POST" });
export const addImpact = (id: string, body: { target_type: ObjType; target_id: string; impact_kind: ImpactKind; description?: string }) =>
  request<{ id: string }>(`/api/change-requests/${enc(id)}/impacts`, { method: "POST", json: body });
export const decideImpact = (id: string, status: "CONFIRMED" | "DISMISSED", impact_kind?: ImpactKind) =>
  request<{ id: string }>(`/api/change-impacts/${enc(id)}`, { method: "PATCH", json: { status, impact_kind } });
export const requestCrApproval = (id: string) => request<{ approval_id: string }>(`/api/change-requests/${enc(id)}/request-approval`, { method: "POST" });

export const traceObjects = (pid: string, type: ObjType, q?: string) => request<TraceObj[]>(`/api/projects/${enc(pid)}/trace/objects${qs({ type, q })}`);
export const traceRules = () => request<TraceRules>("/api/trace/rules");
export const linksOf = (pid: string, type: ObjType, id: string) => request<LinksOf>(`/api/projects/${enc(pid)}/links/of/${type}/${enc(id)}`);
export const createLink = (pid: string, body: { source_type: ObjType; source_id: string; relation_type: string; target_type: ObjType; target_id: string; note?: string }) =>
  request<{ id: string }>(`/api/projects/${enc(pid)}/links`, { method: "POST", json: body });
export const deleteLink = (id: string) => request<void>(`/api/links/${enc(id)}`, { method: "DELETE" });

// ---- SI-G: traceability engine ----

export const traceMatrix = (pid: string) => request<TraceMatrix>(`/api/projects/${enc(pid)}/trace/matrix`);
export const traceGraph = (pid: string, type: ObjType, id: string, depth: number, includeProposed: boolean) =>
  request<TraceGraph>(`/api/projects/${enc(pid)}/trace/graph${qs({ type, id, depth: String(depth), include_proposed: includeProposed ? "true" : undefined })}`);
export const traceProposals = (pid: string) => request<Proposal[]>(`/api/projects/${enc(pid)}/trace/proposals`);
export const traceIntegrity = (pid: string) => request<Integrity>(`/api/projects/${enc(pid)}/trace/integrity`);
export const decideLink = (id: string, approve: boolean) => request<unknown>(`/api/links/${enc(id)}/decision`, { method: "POST", json: { approve } });
