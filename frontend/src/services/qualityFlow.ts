import { request } from "@/services/api";
import type { Coverage, ExecView, RetestItem } from "@/types/qualityFlow";

const enc = encodeURIComponent;

export const getExecView = (runId: string) => request<ExecView>(`/api/test-runs/${enc(runId)}/execute`);
export const getRetestQueue = (projectId?: string | null) => request<RetestItem[]>(`/api/quality/retest${projectId ? `?project=${enc(projectId)}` : ""}`);
export const getCoverage = (projectId: string) => request<Coverage>(`/api/projects/${enc(projectId)}/quality/coverage`);
