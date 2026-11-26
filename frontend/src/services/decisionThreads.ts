import { request } from "@/services/api";
import type { Certainty, DecisionThread, ThreadList, ThreadState } from "@/types/decisionThread";

const enc = encodeURIComponent;

export function threadQuery(f: { state?: ThreadState; q?: string; changed_only?: boolean }): string {
  const p = new URLSearchParams();
  if (f.state) p.set("state", f.state);
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.changed_only) p.set("changed_only", "true");
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const listThreads = (projectId: string, f: { state?: ThreadState; q?: string; changed_only?: boolean } = {}) =>
  request<ThreadList>(`/api/projects/${enc(projectId)}/decision-threads${threadQuery(f)}`);
export const rebuildThreads = (projectId: string) => request<Record<string, number>>(`/api/projects/${enc(projectId)}/decision-threads/rebuild`, { method: "POST" });
export const setCertainty = (itemId: string, certainty: Certainty) =>
  request<DecisionThread>(`/api/decision-thread-items/${enc(itemId)}`, { method: "PATCH", json: { certainty } });
