import { request } from "@/services/api";
import type { ChatMessage } from "@/types/chat";
import type { LogKind, TimelineEntry, WorkAi, WorkDetail } from "@/types/work";
import type { WorkKind } from "@/types/workspace";

const path = (kind: WorkKind, id: string) => `/api/work/${encodeURIComponent(kind)}/${encodeURIComponent(id)}`;

export const getWorkDetail = (kind: WorkKind, id: string) => request<WorkDetail>(path(kind, id));
export const addWorkLog = (kind: WorkKind, id: string, body: { kind: LogKind; body: string; ref_path?: string | null }) =>
  request<Extract<TimelineEntry, { type: "LOG" }>>(`${path(kind, id)}/logs`, { method: "POST", json: body });
export const deleteWorkLog = (logId: string) => request<void>(`/api/work-logs/${encodeURIComponent(logId)}`, { method: "DELETE" });

/** The AI panel's conversation (messages: getChatSession) and whether this project's records may go to AI. */
export const getWorkAi = (kind: WorkKind, id: string) => request<WorkAi>(`${path(kind, id)}/ai`);
export const askWorkAi = (kind: WorkKind, id: string, content: string) =>
  request<{ session_id: string; question: ChatMessage; answer: ChatMessage }>(`${path(kind, id)}/ai`, { method: "POST", json: { content } });
