import { request } from "@/services/api";
import type { Report, ReportCreate, ReportDetail, ReportKindInfo, ReportSection, VersionSummary } from "@/types/report";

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
