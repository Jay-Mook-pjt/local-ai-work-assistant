import type { CrStatus, CrType, ImpactKind, ObjType, ReqCategory, ReqPriority, ReqStatus, TraceRules } from "@/types/req";
import type { GraphEdge, GraphNode } from "@/types/trace";

export const REQ_STATUSES: ReqStatus[] = ["DRAFT", "REVIEW", "APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED", "DEFERRED", "REJECTED"];
export const REQ_STATUS_LABEL: Record<ReqStatus, string> = {
  DRAFT: "초안", REVIEW: "검토", APPROVED: "승인", IN_PROGRESS: "진행 중", IMPLEMENTED: "구현 완료", VERIFIED: "검증 완료", REJECTED: "기각", DEFERRED: "보류",
};
export const REQ_STATUS_TONE: Record<ReqStatus, string> = {
  DRAFT: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  REVIEW: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  APPROVED: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  IN_PROGRESS: "bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300",
  IMPLEMENTED: "bg-teal-100 text-teal-800 dark:bg-teal-500/15 dark:text-teal-300",
  VERIFIED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  REJECTED: "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
  DEFERRED: "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};
export const CATEGORIES: ReqCategory[] = ["FUNCTIONAL", "NON_FUNCTIONAL", "INTERFACE", "DATA", "SECURITY", "PERFORMANCE", "OTHER"];
export const CATEGORY_LABEL: Record<ReqCategory, string> = { FUNCTIONAL: "기능", NON_FUNCTIONAL: "비기능", INTERFACE: "인터페이스", DATA: "데이터", SECURITY: "보안", PERFORMANCE: "성능", OTHER: "기타" };
export const PRIORITIES: ReqPriority[] = ["HIGH", "MEDIUM", "LOW"];
export const PRIORITY_LABEL: Record<ReqPriority, string> = { HIGH: "높음", MEDIUM: "보통", LOW: "낮음" };

export const CR_STATUSES: CrStatus[] = ["DRAFT", "SUBMITTED", "REVIEW", "APPROVED", "IMPLEMENTED", "REJECTED", "WITHDRAWN"];
export const CR_STATUS_LABEL: Record<CrStatus, string> = {
  DRAFT: "작성 중", SUBMITTED: "제출", ANALYZING: "분석 중", REVIEW: "검토", APPROVED: "승인", REJECTED: "기각", WITHDRAWN: "철회", IMPLEMENTED: "반영 완료",
};
export const CR_STATUS_TONE: Record<CrStatus, string> = {
  DRAFT: REQ_STATUS_TONE.DRAFT, SUBMITTED: REQ_STATUS_TONE.IN_PROGRESS, ANALYZING: REQ_STATUS_TONE.IN_PROGRESS, REVIEW: REQ_STATUS_TONE.REVIEW,
  APPROVED: REQ_STATUS_TONE.APPROVED, REJECTED: REQ_STATUS_TONE.REJECTED, WITHDRAWN: REQ_STATUS_TONE.DEFERRED, IMPLEMENTED: REQ_STATUS_TONE.VERIFIED,
};
export const CR_TYPES: CrType[] = ["SCOPE_ADD", "SCOPE_CHANGE", "SCOPE_REMOVE", "SCHEDULE", "TECHNICAL", "OTHER"];
export const CR_TYPE_LABEL: Record<CrType, string> = { SCOPE_ADD: "범위 추가", SCOPE_CHANGE: "범위 변경", SCOPE_REMOVE: "범위 축소", SCHEDULE: "일정 변경", TECHNICAL: "기술 변경", OTHER: "기타" };
export const IMPACT_KINDS: ImpactKind[] = ["MODIFY", "ADD", "REMOVE", "RETEST", "RESCHEDULE", "REVIEW"];
export const IMPACT_LABEL: Record<ImpactKind, string> = { MODIFY: "수정", ADD: "추가", REMOVE: "삭제", RETEST: "재테스트", RESCHEDULE: "일정 조정", REVIEW: "검토 필요" };
export const IMPACT_TARGETS: ObjType[] = ["REQUIREMENT", "WBS", "TASK", "DELIVERABLE", "DECISION"];
export const ORIGIN_LABEL: Record<string, string> = { USER: "사용자 지정", RULE: "추적성 규칙", AI: "AI 제안", SYSTEM: "기존 기록" };

/** Relations a `source` object may start, and for each the target types — from the server's rule table (available types only). */
export function relationOptions(rules: TraceRules, source: ObjType): { relation: string; label: string; targets: ObjType[] }[] {
  const avail = new Set(rules.types.filter((t) => t.available).map((t) => t.type));
  const managedElsewhere = new Set(["TASK>IMPLEMENTS>WBS", "WBS>DEPENDS_ON>WBS", "TEST_RESULT>VALIDATES>TEST_CASE", "DEFECT>DERIVED_FROM>TEST_RESULT"]);
  return rules.relations
    .map((r) => ({
      relation: r.relation,
      label: r.label,
      targets: [...new Set(r.pairs.filter((p) => p.sources.includes(source)).flatMap((p) => p.targets))].filter(
        (t) => avail.has(t) && !managedElsewhere.has(`${source}>${r.relation}>${t}`) && !(t === source && r.relation === "DISCUSSED_IN"),
      ),
    }))
    .filter((r) => r.targets.length > 0);
}

/** A change request's impact counts in words, e.g. "확정 2 · 제안 3". */
export function impactSummary(c: Partial<Record<string, number>> | undefined): string {
  if (!c) return "-";
  const parts = [["CONFIRMED", "확정"], ["PROPOSED", "제안"], ["DISMISSED", "제외"]]
    .filter(([k]) => c[k])
    .map(([k, l]) => `${l} ${c[k]}`);
  return parts.join(" · ") || "-";
}

const REQ_FIELD: Record<string, string> = {
  title: "제목", description: "설명", acceptance_criteria: "인수 기준", category: "분류", priority: "우선순위", status: "상태", owner_user_id: "담당자",
  owner_name: "담당자(이름)", current_version: "버전", deleted_at: "삭제", reason: "사유", cr_type: "유형", before_text: "변경 전", after_text: "변경 후",
  requester_name: "요청자", requested_at: "요청일", estimated_days: "추가 일수", analysis: "영향 분석", impact: "영향 추가", impact_status: "영향 확정/제외",
  // SI-I
  precondition: "사전 조건", steps: "수행 절차", expected: "기대 결과", test_level: "테스트 단계", name: "이름", planned_start: "시작 예정", planned_end: "종료 예정",
  case_added: "케이스 추가", case_removed: "케이스 제외", result: "결과", severity: "심각도", steps_to_reproduce: "재현 절차", assignee_user_id: "담당자",
  assignee_name: "담당자(이름)", reopen_count: "재발생 횟수",
};
export const fieldLabel = (f: string) => REQ_FIELD[f] ?? f;
export const SOURCE_LABEL: Record<string, string> = { USER: "", APPROVAL: "승인", CHANGE_REQUEST: "변경 요청", SYSTEM: "시스템", BASELINE: "기준 확정" };

// ---- SI-G: graph layout ----

export interface Placed extends GraphNode {
  x: number;
  y: number;
}

/** Layered layout: one column per distance from the root, nodes of a column sorted by type then label. */
export function layoutGraph(nodes: GraphNode[], colW: number, rowH: number): { placed: Placed[]; width: number; height: number } {
  const cols = new Map<number, GraphNode[]>();
  for (const n of nodes) cols.set(n.depth, [...(cols.get(n.depth) ?? []), n]);
  let maxRows = 0;
  const placed: Placed[] = [];
  for (const [d, ns] of [...cols.entries()].sort((a, b) => a[0] - b[0])) {
    ns.sort((a, b) => (a.type === b.type ? a.label.localeCompare(b.label, "ko") : a.type.localeCompare(b.type)));
    maxRows = Math.max(maxRows, ns.length);
    ns.forEach((n, i) => placed.push({ ...n, x: d * colW, y: i * rowH }));
  }
  const depth = Math.max(0, ...nodes.map((n) => n.depth));
  return { placed, width: (depth + 1) * colW, height: Math.max(1, maxRows) * rowH };
}

/** Edges whose both ends are placed (the server may cut a large graph). */
export const drawable = (edges: GraphEdge[], placed: Placed[]) => {
  const keys = new Set(placed.map((p) => p.key));
  return edges.filter((e) => keys.has(e.source) && keys.has(e.target));
};

export const pctText = (v: number | null) => (v === null ? "-" : `${Math.round(v * 100)}%`);
