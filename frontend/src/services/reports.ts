import { request } from "@/services/api";
import type { PersonalKind, Report, ReportCreate, ReportDetail, ReportKindInfo, ReportSection, ReportTemplate, TemplateSection, VersionSummary } from "@/types/report";

const enc = encodeURIComponent;

function qs(params: Record<string, string | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const reportKinds = () => request<ReportKindInfo[]>("/api/reports/kinds");
export const listReports = (f: { project?: string; kind?: string; status?: string } = {}) => request<Report[]>(`/api/reports${qs(f)}`);
export const createReport = (body: ReportCreate) => request<Report>("/api/reports", { method: "POST", json: body });
export const getReport = (id: string, version?: number) =>
  request<ReportDetail>(version ? `/api/reports/${enc(id)}/versions/${version}` : `/api/reports/${enc(id)}`);
export const listVersions = (id: string) => request<VersionSummary[]>(`/api/reports/${enc(id)}/versions`);
export const editReport = (id: string, body: { sections: Pick<ReportSection, "key" | "title" | "body">[]; title?: string; note?: string; base_version: number }) =>
  request<ReportDetail>(`/api/reports/${enc(id)}`, { method: "PUT", json: body });
export const restoreVersion = (id: string, n: number) => request<ReportDetail>(`/api/reports/${enc(id)}/versions/${n}/restore`, { method: "POST" });
export const regenerateReport = (id: string, confirm = false) => request<Report>(`/api/reports/${enc(id)}/regenerate`, { method: "POST", json: { confirm } });
export const finalizeReport = (id: string) => request<Report>(`/api/reports/${enc(id)}/finalize`, { method: "POST" });
export const reopenReport = (id: string) => request<Report>(`/api/reports/${enc(id)}/reopen`, { method: "POST" });
export const deleteReport = (id: string) => request<void>(`/api/reports/${enc(id)}`, { method: "DELETE" });
export const exportUrl = (id: string, format: "docx" | "pdf", version?: number) =>
  `/api/reports/${enc(id)}/export${qs({ format, version: version ? String(version) : undefined })}`;

// ---- SI-J: report templates ----
export const listTemplates = (f: { kind?: string; project_id?: string; include_inactive?: boolean } = {}) =>
  request<ReportTemplate[]>(`/api/report-templates${qs({ kind: f.kind, project_id: f.project_id, include_inactive: f.include_inactive ? "true" : undefined })}`);
export const getTemplate = (id: string) => request<ReportTemplate>(`/api/report-templates/${enc(id)}`);
export const createTemplate = (body: { kind: string; name: string; project_id: string | null; sections: TemplateSection[] }) =>
  request<ReportTemplate>("/api/report-templates", { method: "POST", json: body });
export const updateTemplate = (id: string, body: { name?: string; sections?: TemplateSection[]; active?: boolean }) =>
  request<ReportTemplate>(`/api/report-templates/${enc(id)}`, { method: "PATCH", json: body });
export function uploadTemplateForm(id: string, file: File) {
  const form = new FormData();
  form.append("file", file);
  return request<ReportTemplate>(`/api/report-templates/${enc(id)}/docx`, { method: "POST", body: form });
}
export const clearTemplateForm = (id: string) => request<ReportTemplate>(`/api/report-templates/${enc(id)}/docx`, { method: "DELETE" });
export const templateFormUrl = (id: string) => `/api/report-templates/${enc(id)}/docx`;

// Role-based workspace PHASE 8: my own work reports (opened, edited and submitted like any report at /reports/{id})
export const listMyReports = () => request<Report[]>("/api/me/reports");
export const createMyReport = (body: { kind: PersonalKind; project_id?: string | null; period_start?: string; period_end?: string }) =>
  request<Report>("/api/me/reports", { method: "POST", json: body });
