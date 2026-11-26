import { request } from "@/services/api";
import type { Finding, FindingFilter, FindingList, FindingType } from "@/types/finding";

const enc = encodeURIComponent;

export function findingsQuery(f: FindingFilter): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v) p.set(k, String(v).trim());
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listFindings = (projectId: string, f: FindingFilter = {}) => request<FindingList>(`/api/projects/${enc(projectId)}/findings${findingsQuery(f)}`);
export const meetingFindings = (meetingId: string) => request<Finding[]>(`/api/meetings/${enc(meetingId)}/findings`);
export const rescanFindings = (projectId: string) =>
  request<Partial<Record<FindingType, number>>>(`/api/projects/${enc(projectId)}/findings/rescan`, { method: "POST" });
