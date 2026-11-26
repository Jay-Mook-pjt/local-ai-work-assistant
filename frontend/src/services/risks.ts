import { request } from "@/services/api";
import type { RiskJob, RiskList, RiskSignal, RiskStatus, RiskThresholdValues, RiskThresholds, RiskType } from "@/types/risk";

const enc = encodeURIComponent;

export function risksQuery(f: { status?: RiskStatus | "ALL"; type?: RiskType }): string {
  const p = new URLSearchParams();
  if (f.status && f.status !== "OPEN") p.set("status", f.status);
  if (f.type) p.set("type", f.type);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listRisks = (projectId: string, f: { status?: RiskStatus | "ALL"; type?: RiskType } = {}) =>
  request<RiskList>(`/api/projects/${enc(projectId)}/risks${risksQuery(f)}`);
export const setRiskStatus = (id: string, status: "OPEN" | "DISMISSED") =>
  request<RiskSignal>(`/api/risk-signals/${enc(id)}`, { method: "PATCH", json: { status } });
export const requestRiskSummary = (projectId: string) => request<RiskJob>(`/api/projects/${enc(projectId)}/risks/summary`, { method: "POST" });
export const getRiskThresholds = () => request<RiskThresholds>("/api/settings/risk");
export const saveRiskThresholds = (values: RiskThresholdValues) => request<RiskThresholds>("/api/settings/risk", { method: "PUT", json: values });
