import { request } from "@/services/api";
import type { CommonIssues, MeetingCandidates } from "@/types/ai";

const enc = encodeURIComponent;

export const meetingCandidates = (mid: string) => request<MeetingCandidates>(`/api/meetings/${enc(mid)}/candidates`);
export const runMeetingCandidates = (mid: string) => request<{ job_id: string }>(`/api/meetings/${enc(mid)}/candidates`, { method: "POST" });
export const analyseCrWithAi = (cid: string) => request<{ job_id: string }>(`/api/change-requests/${enc(cid)}/analyze-ai`, { method: "POST" });
export const commonIssues = () => request<CommonIssues>("/api/portfolio/common-issues");
export const decideCandidate = (id: string, approve: boolean, edits?: Record<string, unknown>, note?: string) =>
  request<{ status: string }>(`/api/approvals/${enc(id)}/${approve ? "approve" : "reject"}`, { method: "POST", json: { edits: edits ?? null, note: note || null } });
