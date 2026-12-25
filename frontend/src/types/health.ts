export interface ComponentStatus {
  ok: boolean;
  detail?: string | null;
  version?: string | null;
  latency_ms?: number | null;
  models?: string[] | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  env: string;
  llm_model: string;
  version?: string | null; // ops/dev PHASE 1: VERSION file
  commit?: string | null; // git commit of the running backend checkout
  dirty?: boolean | null; // tracked files changed since that commit
  components: Record<"database" | "ollama" | "stt" | "diarization", ComponentStatus>;
}
