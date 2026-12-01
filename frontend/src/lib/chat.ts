import type { ChatSession, ChatSource, ConversationContext, SourceLink } from "@/types/chat";

export type Segment = { kind: "text"; text: string } | { kind: "bold"; text: string } | { kind: "ref"; ref: string } | { kind: "unbacked"; text: string };

const TOKEN = /(\*\*[^*\n]+\*\*|\[S\d+\]|\(근거 없음\))/g;

/** One answer line → plain text, **bold**, [S#] citation chips and the "(근거 없음)" marker. Never HTML. */
export function parseLine(line: string): Segment[] {
  return line
    .split(TOKEN)
    .filter((p) => p !== "")
    .map((p): Segment => {
      if (/^\[S\d+\]$/.test(p)) return { kind: "ref", ref: p.slice(1, -1) };
      if (p === "(근거 없음)") return { kind: "unbacked", text: p };
      if (/^\*\*[^*]+\*\*$/.test(p)) return { kind: "bold", text: p.slice(2, -2) };
      return { kind: "text", text: p };
    });
}

/** Where a record opens: meeting (transcript time), its meeting for a task, the document at its passage, the project. */
export function sourceHref(link: SourceLink): string | null {
  if (!("type" in link)) return null;
  switch (link.type) {
    case "meeting":
      return `/meetings/${encodeURIComponent(link.meeting_id)}${link.ts && /^\d{2}:\d{2}:\d{2}$/.test(link.ts) ? `?ts=${link.ts}` : ""}`;
    case "task":
      return `/meetings/${encodeURIComponent(link.meeting_id)}`;
    case "document":
      return `/documents?doc=${encodeURIComponent(link.document_id)}&chunk=${encodeURIComponent(link.chunk_id)}`;
    case "project":
      return `/projects/${encodeURIComponent(link.project_id)}${link.tab && /^[a-z]+$/.test(link.tab) ? `?tab=${link.tab}` : ""}`;
    case "report":
      return /^[0-9a-f]{32}$/.test(link.report_id) ? `/reports/${link.report_id}` : null;
    case "work":
      return /^(WBS|TASK|DEFECT|TEST)$/.test(link.kind) ? `/me/tasks/${link.kind}/${encodeURIComponent(link.id)}` : null;
    default:
      return null;
  }
}

export const KIND_LABEL: Record<string, string> = {
  MEETING: "회의",
  MEETING_RECORD: "회의 기록",
  TASK: "업무",
  DECISION: "결정",
  ISSUE: "이슈",
  CHANGE: "변경 이력",
  DOCUMENT: "문서",
  PROJECT: "프로젝트",
  FINDING: "연속성 분석",
  // SI-J report records
  REQUIREMENT: "요구사항",
  CHANGE_REQUEST: "변경 요청",
  DELIVERABLE: "산출물",
  TEST: "테스트",
  DEFECT: "결함",
  WBS: "WBS",
  // role-based workspace PHASE 5: a work item's AI panel
  WORK: "이 업무",
  TEST_CASE: "테스트 케이스",
  TEST_RESULT: "테스트 결과",
  TESTS: "테스트·결함",
  WORK_LOG: "업무 기록",
  TECH_ENV: "기술 환경", // PHASE 6
  ACHIEVEMENT: "실적", // PHASE 8 personal report records
  ONGOING: "진행 중",
  PLAN: "예정",
  PERSONAL_REPORT: "개인 업무보고",
};

/** Cited records first (in citation order), then the rest. */
export function orderSources(sources: ChatSource[], content: string): ChatSource[] {
  const order = [...content.matchAll(/\[(S\d+)\]/g)].map((m) => m[1]);
  const pos = (s: ChatSource) => {
    const i = order.indexOf(s.ref);
    return i === -1 ? Number.MAX_SAFE_INTEGER : i;
  };
  return [...sources].sort((a, b) => pos(a) - pos(b) || Number(a.ref.slice(1)) - Number(b.ref.slice(1)));
}

export const EXAMPLE_QUESTIONS = [
  "아직 완료되지 않은 업무는 무엇인가?",
  "지난 회의에서 결정한 사항은?",
  "최근 이슈를 정리해줘",
  "최근 변경된 일정이 있어?",
  "이번 주 주간업무보고 초안을 작성해줘",
];

// ---- Conversational assistant PHASE 3: the /assistant list keeps the three kinds of conversations apart ----------------------

export type SessionKind = "ALL" | "GENERAL" | "WORK" | "DEV";
export const SESSION_KINDS: { id: SessionKind; label: string }[] = [
  { id: "ALL", label: "전체" },
  { id: "GENERAL", label: "일반" },
  { id: "WORK", label: "업무 패널" },
  { id: "DEV", label: "개발 지원" },
];

/** GENERAL = asked here · WORK = a work item's AI panel (WBS · task · defect · test) · DEV = development support. */
export const sessionKind = (s: Pick<ChatSession, "context_type">): Exclude<SessionKind, "ALL"> =>
  !s.context_type ? "GENERAL" : s.context_type === "DEV" ? "DEV" : "WORK";

export const sessionsOfKind = <S extends Pick<ChatSession, "context_type">>(list: S[], kind: SessionKind): S[] =>
  kind === "ALL" ? list : list.filter((s) => sessionKind(s) === kind);

// ---- Conversational assistant PHASE 4: what an answer took from the conversation ----------------------------------------------

/** "이전 대화 5턴 참고 · 1턴 제외(권한·범위)" — null when the answer used no conversation. */
export function contextLine(c: ConversationContext | undefined | null): string | null {
  if (!c) return null;
  const used = c.recent + c.earlier;
  const parts: string[] = [];
  if (used) parts.push(`이전 대화 ${used}턴 참고${c.earlier ? ` (최근 ${c.recent}턴 전체 · ${c.earlier}턴 요지)` : ""}`);
  if (c.excluded) parts.push(`${c.excluded}턴 제외(권한·범위)`);
  if (c.follow_up && c.topic_from_before) parts.push(`이어서 찾은 주제: ${c.topic_from_before}`);
  return parts.length ? parts.join(" · ") : null;
}
