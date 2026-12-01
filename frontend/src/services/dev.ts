import { request } from "@/services/api";
import type { DevAsk, DevAskResult, DevHistoryItem, TechEnv, TechEnvFields } from "@/types/dev";

const enc = encodeURIComponent;

export const getTechEnv = (projectId: string) => request<TechEnv>(`/api/projects/${enc(projectId)}/tech-env`);
export const putTechEnv = (projectId: string, body: Partial<TechEnvFields> & { approved_libraries?: string[] }) =>
  request<TechEnv>(`/api/projects/${enc(projectId)}/tech-env`, { method: "PUT", json: body });
/** The answer is made after the request: poll getChatSession(session_id). */
export const askDev = (body: DevAsk) => request<DevAskResult>("/api/dev/assist", { method: "POST", json: body });
export const devHistory = (projectId?: string | null) => request<DevHistoryItem[]>(`/api/dev/history${projectId ? `?project=${enc(projectId)}` : ""}`);
