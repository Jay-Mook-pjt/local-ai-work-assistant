import type { BriefingDetail, BriefingItem } from "@/types/briefing";

/** Display order of the record sections (keys from the backend). */
export const SECTION_ORDER = [
  "record_questions",
  "overdue_tasks",
  "open_tasks",
  "last_decisions",
  "open_issues",
  "schedule_changes",
  "recent_meetings",
  "related_documents",
] as const;

export const STATUS_LABEL: Record<string, string> = { PENDING: "AI 제안 작성 중", READY: "완료", FAILED: "실패" };

/** Refs actually cited anywhere in the briefing, in first-use order. */
export function citedRefs(b: Pick<BriefingDetail, "content">): string[] {
  const seen: string[] = [];
  const add = (items: BriefingItem[] | undefined) => items?.forEach((i) => i.refs.forEach((r) => !seen.includes(r) && seen.push(r)));
  const c = b.content;
  if (!c) return seen;
  add(c.ai?.questions);
  add(c.ai?.agenda);
  for (const k of SECTION_ORDER) add(c.sections[k]?.items);
  for (const [k, s] of Object.entries(c.sections)) if (!(SECTION_ORDER as readonly string[]).includes(k)) add(s.items);
  return seen;
}

export function isEmptyBriefing(b: Pick<BriefingDetail, "content">): boolean {
  const c = b.content;
  if (!c) return true;
  return Object.values(c.sections).every((s) => s.items.length === 0) && !c.ai?.questions.length && !c.ai?.agenda.length;
}
