import { request, uploadWithProgress } from "@/services/api";
import type { DelivGaps, DelivStatus, DelivType, Deliverable, DeliverableDetail } from "@/types/deliv";

const enc = encodeURIComponent;
const qs = (o: Record<string, string | undefined>) => {
  const p = new URLSearchParams(Object.entries(o).filter(([, v]) => v) as [string, string][]).toString();
  return p ? `?${p}` : "";
};

export const listDelivTypes = (pid: string) => request<DelivType[]>(`/api/projects/${enc(pid)}/deliverable-types`);
export const addDelivType = (pid: string, body: { name: string; default_phase?: string | null; required?: boolean }) =>
  request<DelivType>(`/api/projects/${enc(pid)}/deliverable-types`, { method: "POST", json: body });
export const listDeliverables = (pid: string | null, f: { status?: DelivStatus | ""; type_id?: string; q?: string } = {}) =>
  request<Deliverable[]>(`${pid ? `/api/projects/${enc(pid)}` : "/api"}/deliverables${qs({ status: f.status || undefined, type_id: pid ? f.type_id || undefined : undefined, q: f.q || undefined })}`);
export const delivGaps = (pid: string) => request<DelivGaps>(`/api/projects/${enc(pid)}/deliverables/gaps`);
export const getDeliverable = (id: string) => request<DeliverableDetail>(`/api/deliverables/${enc(id)}`);
export const createDeliverable = (pid: string, body: Partial<Deliverable> & { title: string; type_id: string }) =>
  request<Deliverable>(`/api/projects/${enc(pid)}/deliverables`, { method: "POST", json: body });
export const updateDeliverable = (id: string, body: Partial<Deliverable>) => request<Deliverable>(`/api/deliverables/${enc(id)}`, { method: "PATCH", json: body });
export const deleteDeliverable = (id: string) => request<void>(`/api/deliverables/${enc(id)}`, { method: "DELETE" });
export const moveDeliverable = (id: string, to: string, note?: string, extra: { submitted_at?: string | null; submitted_to?: string | null } = {}) =>
  request<Deliverable>(`/api/deliverables/${enc(id)}/transition`, { method: "POST", json: { to, note: note || null, ...extra } });
export const requestDelivApproval = (id: string) => request<{ approval_id: string }>(`/api/deliverables/${enc(id)}/request-approval`, { method: "POST" });
export function uploadDelivVersion(id: string, file: File, note: string, onProgress?: (r: number) => void) {
  const form = new FormData();
  form.append("file", file);
  if (note.trim()) form.append("note", note.trim());
  return uploadWithProgress<{ version: number; document_id: string; status: DelivStatus }>(`/api/deliverables/${enc(id)}/versions`, form, onProgress);
}
export function addExistingDocument(id: string, documentId: string, note: string) {
  const form = new FormData();
  form.append("document_id", documentId);
  if (note.trim()) form.append("note", note.trim());
  return uploadWithProgress<{ version: number; document_id: string; status: DelivStatus }>(`/api/deliverables/${enc(id)}/versions`, form);
}
