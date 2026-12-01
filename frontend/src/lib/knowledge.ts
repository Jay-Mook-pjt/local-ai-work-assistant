import { FILE_TYPES, type FileType, type KnowledgeCategory, type TextStatus } from "@/types/knowledge";

export const MAX_DOCUMENT_MB = 50;
export const ACCEPT = FILE_TYPES.map((t) => `.${t}`).join(",");

export const TEXT_STATUS_LABEL: Record<TextStatus, string> = {
  PENDING: "색인 대기",
  EXTRACTED: "검색 가능",
  NO_TEXT: "텍스트 없음",
  FAILED: "읽기 실패",
};

export const FILE_TYPE_LABEL: Record<FileType, string> = { pdf: "PDF", docx: "Word", xlsx: "Excel", pptx: "PowerPoint", txt: "텍스트", md: "Markdown" };

/** Quick client-side check; the backend validates again (MIME, signature, zip safety). */
export function validateDocument(file: { name: string; size: number }): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!(FILE_TYPES as readonly string[]).includes(ext)) return `지원하지 않는 형식입니다. (${FILE_TYPES.map((t) => t.toUpperCase()).join(", ")}만 가능)`;
  if (file.size === 0) return "빈 파일입니다.";
  if (file.size > MAX_DOCUMENT_MB * 1024 * 1024) return `파일 크기가 ${MAX_DOCUMENT_MB}MB를 초과합니다.`;
  return null;
}

/** Splits text into plain / highlighted parts for the matched search words (case-insensitive, longest word first). */
export function highlight(text: string, words: string[]): { text: string; hit: boolean }[] {
  const ws = [...new Set(words.filter((w) => w.trim().length > 0))].sort((a, b) => b.length - a.length);
  if (!ws.length) return [{ text, hit: false }];
  const re = new RegExp(`(${ws.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return text
    .split(re)
    .filter((p) => p !== "")
    .map((p) => ({ text: p, hit: ws.some((w) => w.toLowerCase() === p.toLowerCase()) }));
}

/** Meeting search hit → link to the meeting: transcript passages open the transcript at their time, other records the minutes. */
export function meetingHitHref(h: { meeting_id: string; source_type: string; timestamp: string }): string {
  const base = `/meetings/${encodeURIComponent(h.meeting_id)}`;
  if (h.source_type === "TRANSCRIPT" && /^\d{2}:\d{2}:\d{2}$/.test(h.timestamp)) return `${base}?ts=${h.timestamp}`;
  return base;
}

// Role-based workspace PHASE 6 — kinds of knowledge (backend services/knowledge/index.CATEGORIES)
export const CATEGORY_LABEL: Record<KnowledgeCategory, string> = {
  DEV_GUIDE: "개발 가이드",
  API_SPEC: "API 명세",
  DESIGN: "설계 문서",
  INCIDENT: "장애 · 해결 사례",
  OPERATION: "운영 매뉴얼",
  OTHER: "기타",
};
export const CATEGORIES = Object.keys(CATEGORY_LABEL) as KnowledgeCategory[];
