import type { HealthResponse } from "@/types/health";

// Ops/dev separation PHASE 1: the development badge's text, from the backend the screen actually talks to.
export function envLabel(h: Pick<HealthResponse, "env" | "version" | "commit" | "dirty"> | null): { text: string; wrong: boolean } {
  if (!h) return { text: "개발 환경 · 백엔드 확인 중", wrong: false };
  if (h.env !== "dev") return { text: `경고: 운영(${h.env}) 백엔드에 연결됨`, wrong: true };
  const commit = h.commit ? ` · ${h.commit}${h.dirty ? "+수정" : ""}` : "";
  return { text: `개발 환경 · v${h.version ?? "?"}${commit}`, wrong: false };
}
