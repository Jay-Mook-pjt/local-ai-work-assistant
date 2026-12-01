// Role-based workspace PHASE 5: pure helpers of the work item screen (app/me/tasks/[kind]/[id]).
import type { ObjType } from "@/types/req";
import type { LogKind, WorkLink } from "@/types/work";
import type { WorkKind } from "@/types/workspace";

export const WORK_KINDS: readonly WorkKind[] = ["WBS", "TASK", "DEFECT", "TEST"];
export const isWorkKind = (k: string): k is WorkKind => (WORK_KINDS as readonly string[]).includes(k);

export const LINK_GROUPS: { key: string; label: string; types: ObjType[] }[] = [
  { key: "req", label: "요구사항 · 변경 요청", types: ["REQUIREMENT", "CHANGE_REQUEST"] },
  { key: "meeting", label: "회의 · 결정 · 이슈", types: ["MEETING", "DECISION", "ISSUE"] },
  { key: "doc", label: "문서 · 산출물", types: ["DOCUMENT", "DELIVERABLE"] },
  { key: "work", label: "일정 · 업무", types: ["WBS", "TASK"] },
  { key: "test", label: "테스트 · 결함", types: ["TEST_CASE", "TEST_RESULT", "DEFECT"] },
];

/** Links by group (empty groups left out); confirmed before proposed, rejected never shown. */
export function groupLinks(links: WorkLink[]): { key: string; label: string; items: WorkLink[] }[] {
  const shown = links.filter((l) => l.approval_status !== "REJECTED");
  return LINK_GROUPS.map((g) => ({
    key: g.key,
    label: g.label,
    items: shown.filter((l) => g.types.includes(l.other.type)).sort((a, b) => Number(a.approval_status === "PROPOSED") - Number(b.approval_status === "PROPOSED")),
  })).filter((g) => g.items.length > 0);
}

export const LOG_KIND_LABEL: Record<LogKind, string> = { COMMENT: "댓글", WORK: "수행 기록", CODE_REF: "코드 참조" };
export const BODY_MAX = 4000;
export const PATH_MAX = 300;

/** The same checks as the backend (services/work_detail.add_log), so the form explains before sending. */
export function logError(kind: LogKind, body: string, path: string): string | null {
  const p = path.trim();
  if (body.length > BODY_MAX) return `내용은 ${BODY_MAX}자 이내로 적으세요.`;
  if (kind === "CODE_REF") {
    if (!p) return "코드 경로를 적으세요. 예: src/pay/api.py:42";
    if (p.length > PATH_MAX) return `코드 경로는 ${PATH_MAX}자 이내로 적으세요.`;
    if (p.includes("://")) return "코드 경로에는 주소(URL)가 아닌 파일 경로를 적으세요.";
    return null;
  }
  return body.trim() ? null : "내용을 적으세요.";
}

/** Questions offered in the AI panel; every answer cites the records, suggestions are shown apart. */
export const AI_PROMPTS: { label: string; question: string }[] = [
  { label: "바뀐 요구사항 요약", question: "이 업무와 연결된 요구사항과 결정 중 최근 바뀐 내용을 요약해 줘" },
  { label: "예외 처리 제안", question: "이 업무에서 고려해야 할 예외 처리와 오류 상황을 제안해 줘" },
  { label: "테스트 케이스 초안", question: "이 업무를 검증할 테스트 케이스 초안을 만들어 줘" },
];
