import { request } from "@/services/api";
import type { Briefing, BriefingCreate, BriefingDetail } from "@/types/briefing";

const enc = encodeURIComponent;

export const createBriefing = (projectId: string, body: BriefingCreate) =>
  request<BriefingDetail>(`/api/projects/${enc(projectId)}/briefings`, { method: "POST", json: body });
export const listBriefings = (projectId: string) => request<Briefing[]>(`/api/projects/${enc(projectId)}/briefings`);
export const meetingBriefing = (meetingId: string) => request<BriefingDetail | null>(`/api/meetings/${enc(meetingId)}/briefing`);
export const getBriefing = (id: string) => request<BriefingDetail>(`/api/briefings/${enc(id)}`);
export const regenerateBriefing = (id: string) => request<BriefingDetail>(`/api/briefings/${enc(id)}/regenerate`, { method: "POST" });
export const deleteBriefing = (id: string) => request<void>(`/api/briefings/${enc(id)}`, { method: "DELETE" });
