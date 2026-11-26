import { request } from "@/services/api";
import type { ProjectIntelligence } from "@/types/intelligence";

export const getProjectIntelligence = (projectId: string) => request<ProjectIntelligence>(`/api/projects/${encodeURIComponent(projectId)}/intelligence`);
