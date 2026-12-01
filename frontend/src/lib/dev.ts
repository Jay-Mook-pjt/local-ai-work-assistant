// Role-based workspace PHASE 6: pure helpers of the development-support screen (app/dev).
import type { DevMode } from "@/types/dev";

export const DEV_MODES: { id: DevMode; label: string; hint: string; material: "required" | "optional" | "none"; materialLabel: string; placeholder: string }[] = [
  { id: "CODE_DRAFT", label: "코드 초안", hint: "기술 환경과 연결한 업무를 바탕으로 코드 초안을 제안합니다.", material: "optional", materialLabel: "참고할 기존 코드 (선택)",
    placeholder: "예: 청약서 저장 API에 필수 항목 검증을 추가해 줘" },
  { id: "CODE_REVIEW", label: "코드 검토", hint: "붙여 넣은 코드의 문제점과 코딩 규칙 위반을 찾습니다. 코드를 실행하지 않습니다.", material: "required",
    materialLabel: "검토할 코드", placeholder: "예: 예외 처리와 트랜잭션 위주로 봐 줘" },
  { id: "ERROR_LOG", label: "오류 로그 분석", hint: "원인 후보와 확인 순서를 제안하고, 비슷한 결함·장애 기록을 함께 찾습니다.", material: "required",
    materialLabel: "오류 로그", placeholder: "예: 결제 승인 때 나는 오류야" },
  { id: "TEST_CASES", label: "테스트 케이스 초안", hint: "정상·경계·예외 경우를 포함한 테스트 케이스 표를 제안합니다.", material: "optional",
    materialLabel: "참고 자료 (선택)", placeholder: "예: 청약서 입력 화면의 필수 항목 검증" },
  { id: "SIMILAR", label: "유사 장애 찾기", hint: "AI 없이 이 프로젝트의 결함과 장애 사례 문서에서 비슷한 기록을 찾습니다(해결된 것·검증된 지식 우선).",
    material: "optional", materialLabel: "오류 메시지 (선택)", placeholder: "예: PaymentTimeoutException" },
];

export const REQUEST_MAX = 2000;
export const MATERIAL_MAX = 12000;

/** The same checks as the backend before sending. */
export function devError(mode: DevMode, request: string, material: string, hasWork: boolean): string | null {
  const m = DEV_MODES.find((x) => x.id === mode);
  if (!m) return "도구를 고르세요.";
  if (request.length > REQUEST_MAX) return `요청은 ${REQUEST_MAX}자 이내로 적으세요.`;
  if (material.length > MATERIAL_MAX) return `붙여 넣은 내용은 ${MATERIAL_MAX.toLocaleString()}자 이내여야 합니다.`;
  if (m.material === "required" && !material.trim()) return mode === "CODE_REVIEW" ? "검토할 코드를 붙여 넣으세요." : "분석할 오류 로그를 붙여 넣으세요.";
  if (!request.trim() && !material.trim() && !hasWork) return "요청 내용을 적으세요.";
  return null;
}

/** "a, b\nc" → ["a", "b", "c"] without blanks or repeats (case-insensitive). */
export function parseList(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[\n,]/)) {
    const v = raw.trim().replace(/\s+/g, " ");
    if (v && !seen.has(v.toLowerCase())) {
      seen.add(v.toLowerCase());
      out.push(v);
    }
  }
  return out;
}

export type Segment = { kind: "text"; text: string } | { kind: "code"; lang: string; text: string };

/** AI suggestion text → plain text and ``` code blocks (rendered as text, never HTML). An unclosed block runs to the end. */
export function splitCode(text: string): Segment[] {
  const out: Segment[] = [];
  const re = /```([\w+#.-]*)\n?([\s\S]*?)(?:```|$)/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push({ kind: "text", text: text.slice(last, m.index) });
    out.push({ kind: "code", lang: m[1] ?? "", text: (m[2] ?? "").replace(/\n$/, "") });
    last = re.lastIndex;
    if (m[0].length === 0) break;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out.filter((s) => s.kind === "code" || s.text.trim());
}
