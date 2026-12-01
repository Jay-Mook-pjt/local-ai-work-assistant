import { request, uploadWithProgress } from "@/services/api";
import type { KnowledgeDocument, KnowledgeDocumentDetail, KnowledgeDocumentUpdate, SearchRequest, SearchResponse, SemanticStatus } from "@/types/knowledge";

const enc = encodeURIComponent;

export interface DocumentFilters {
  project?: string;
  status?: string;
  file_type?: string;
  q?: string;
  category?: string;
  verified?: string; // "true" | "false"
}

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listDocuments = (f: DocumentFilters = {}) => request<KnowledgeDocument[]>(`/api/knowledge-documents${qs({ ...f })}`);
export const listProjectDocuments = (projectId: string) => request<KnowledgeDocument[]>(`/api/projects/${enc(projectId)}/documents`);
export const getDocument = (id: string) => request<KnowledgeDocumentDetail>(`/api/knowledge-documents/${enc(id)}`);
export const updateDocument = (id: string, body: KnowledgeDocumentUpdate) =>
  request<KnowledgeDocument>(`/api/knowledge-documents/${enc(id)}`, { method: "PATCH", json: body });
/** PHASE 6: confirm as verified knowledge (PM / PL, not the uploader) or take it back. */
export const verifyDocument = (id: string, verified: boolean) =>
  request<KnowledgeDocument>(`/api/knowledge-documents/${enc(id)}/verify`, { method: "POST", json: { verified } });
export const reindexDocument = (id: string) => request<KnowledgeDocument>(`/api/knowledge-documents/${enc(id)}/reindex`, { method: "POST" });
export const deleteDocument = (id: string) => request<void>(`/api/knowledge-documents/${enc(id)}`, { method: "DELETE" });
export const downloadUrl = (id: string) => `/api/knowledge-documents/${enc(id)}/download`;
export const search = (body: SearchRequest) => request<SearchResponse>("/api/search", { method: "POST", json: body });
export const semanticStatus = (projectId?: string) =>
  request<SemanticStatus>(`/api/knowledge/semantic${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`);
export const setSemantic = (enabled: boolean) => request<SemanticStatus>("/api/knowledge/semantic", { method: "PUT", json: { enabled } });
export const semanticIndex = (projectId: string) => request<SemanticStatus>(`/api/projects/${encodeURIComponent(projectId)}/semantic-index`, { method: "POST" });

export function uploadDocument(projectId: string, file: File, opts: { title?: string; meetingId?: string }, onProgress?: (r: number) => void) {
  const form = new FormData();
  form.append("file", file);
  if (opts.title?.trim()) form.append("title", opts.title.trim());
  if (opts.meetingId) form.append("meeting_id", opts.meetingId);
  // Streaming route handler (bodies over 10 MB would be cut by the generic rewrite).
  return uploadWithProgress<KnowledgeDocument>(`/api/projects/${enc(projectId)}/documents/upload`, form, onProgress);
}
