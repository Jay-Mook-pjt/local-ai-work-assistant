// PHASE 4 dashboard: what the page shows, computed only from data the existing APIs return (GET /api/dashboard,
// GET /api/portfolio; pending approvals are listed by the page itself). No figure is invented: a row appears only when its count
// is above zero, and every number links to the screen that lists those records.
import type { DashboardOverview, DashboardSummary } from "@/types/meeting";
import type { Portfolio, PortfolioRow } from "@/types/si";

export type ActionRow = { key: string; label: string; count: number; href: string; tone: "danger" | "warning" | "info"; detail?: string };

export function requiredActions(d: DashboardSummary, p: Portfolio | null): ActionRow[] {
  const o: DashboardOverview | undefined = d.overview;
  const active = (p?.projects ?? []).filter((r) => r.status !== "ARCHIVED" && r.status !== "COMPLETED");
  const sum = (f: (r: PortfolioRow) => number) => active.reduce((s, r) => s + f(r), 0);
  const rows: ActionRow[] = [
    { key: "overdue", label: "마감이 지난 업무", count: o?.overdue_tasks ?? 0, href: "/tasks?overdue=1", tone: "danger" },
    { key: "unassigned", label: "담당자가 정해지지 않은 미완료 업무", count: sum((r) => r.tasks.unassigned_open), href: "/tasks", tone: "warning" },
    { key: "workflow", label: "확인을 기다리는 워크플로 단계", count: o?.pending.workflow_steps ?? 0, href: "/workflow", tone: "warning" },
    { key: "failed", label: "멈춘(실패) 워크플로", count: o?.pending.failed_workflows ?? 0, href: "/workflow", tone: "danger" },
    { key: "drafts", label: "검토할 보고서 초안", count: o?.pending.draft_reports ?? 0, href: "/reports?status=DRAFT", tone: "info" },
    { key: "deliv", label: "기한이 지난 산출물", count: sum((r) => r.deliverables.overdue), href: "/deliverables", tone: "danger" },
    { key: "defects", label: "해결되지 않은 치명 결함", count: sum((r) => r.quality.critical_open), href: "/quality", tone: "danger" },
  ];
  const rank = { danger: 0, warning: 1, info: 2 };
  return rows.filter((r) => r.count > 0).sort((a, b) => rank[a.tone] - rank[b.tone]);
}

export type Upcoming = { id: string; date: string; title: string; meta: string; href: string; tone: "default" | "warning" | "danger" };

/** Dated things ahead (next meetings, project end dates, WBS expected end later than planned), soonest first. */
export function upcoming(p: Portfolio | null, today: string, limit = 6): Upcoming[] {
  if (!p) return [];
  const out: Upcoming[] = [];
  for (const r of p.projects) {
    if (r.status === "ARCHIVED" || r.status === "COMPLETED") continue;
    if (r.next_meeting && r.next_meeting.date >= today)
      out.push({ id: `m-${r.next_meeting.id}`, date: r.next_meeting.date, title: r.next_meeting.title, meta: `회의 · ${r.name}`, href: `/meetings/${r.next_meeting.id}`, tone: "default" });
    if (r.period && r.period.end >= today)
      out.push({
        id: `e-${r.id}`,
        date: r.period.end,
        title: "프로젝트 종료 예정",
        meta: `${r.name} · D-${r.period.remaining_days}`,
        href: `/projects/${r.id}`,
        tone: r.behind_schedule ? "warning" : "default",
      });
    if (r.wbs?.expected_end && r.wbs.project_slip_days > 0)
      out.push({
        id: `w-${r.id}`,
        date: r.wbs.expected_end,
        title: `WBS 예상 종료 (계획보다 ${r.wbs.project_slip_days}일 늦음)`,
        meta: r.name,
        href: `/projects/${r.id}?tab=wbs`,
        tone: "danger",
      });
  }
  return out.sort((a, b) => a.date.localeCompare(b.date)).slice(0, limit);
}

export type RiskItem = { id: string; project: string; projectId: string; level: string; levelLabel: string; type: string; summary: string; count: number };

const LEVEL_RANK: Record<string, number> = { HIGH: 0, MEDIUM: 1, LOW: 2 };

/** The open risk signals across projects (rule-based, from the records), highest level first. Signals of one
 *  project with the same type, level and sentence (e.g. three tasks without an assignee) are shown once with a count. */
export function topRisks(p: Portfolio | null, limit = 5): RiskItem[] {
  if (!p) return [];
  const grouped = new Map<string, RiskItem>();
  for (const r of p.projects)
    for (const t of r.risk.top) {
      const key = `${r.id}|${t.type_label}|${t.level}|${t.summary}`;
      const g = grouped.get(key);
      if (g) g.count += 1;
      else grouped.set(key, { id: t.id, project: r.name, projectId: r.id, level: t.level, levelLabel: t.level_label, type: t.type_label, summary: t.summary, count: 1 });
    }
  return [...grouped.values()].sort((a, b) => (LEVEL_RANK[a.level] ?? 9) - (LEVEL_RANK[b.level] ?? 9)).slice(0, limit);
}

/** Portfolio rates are fractions (0–1); shown as whole percents. */
export const percent = (fraction: number | null | undefined): number | null => (fraction === null || fraction === undefined ? null : Math.round(fraction * 100));

/** Progress shown for a project: WBS progress when a WBS exists, else the task completion rate; null = not measurable. */
export function projectProgress(r: PortfolioRow): { value: number | null; basis: "WBS" | "업무" | null } {
  if (r.wbs && r.wbs.tasks > 0 && r.wbs.progress !== null) return { value: Math.round(r.wbs.progress), basis: "WBS" }; // already 0–100
  if (r.completion_rate !== null) return { value: percent(r.completion_rate), basis: "업무" }; // a fraction, unlike WBS progress
  return { value: null, basis: null };
}
