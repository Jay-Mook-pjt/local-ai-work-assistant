import { describe, expect, it } from "vitest";
import { percent, projectProgress, requiredActions, topRisks, upcoming } from "./dashboardView";
import type { DashboardSummary } from "@/types/meeting";
import type { Portfolio, PortfolioRow } from "@/types/si";

const row = (over: Partial<PortfolioRow> = {}): PortfolioRow =>
  ({
    id: "p1",
    project_code: "P1",
    name: "청약",
    customer_name: "",
    status: "IN_PROGRESS",
    start_date: "2026-11-01",
    end_date: "2026-12-15",
    closed_at: null,
    pm: [],
    pl: [],
    member_count: 3,
    manager_text: "",
    phase: { current: null, total: 0, done: 0 },
    period: { start: "2026-11-01", end: "2026-12-15", total_days: 45, elapsed_days: 30, remaining_days: 15, elapsed_rate: 0.66 },
    completion_rate: 0.4,
    counted_tasks: 10,
    completed_tasks: 4,
    behind_schedule: false,
    tasks: { total: 10, open: 6, overdue: 1, unassigned_open: 2 },
    meetings_held: 3,
    latest_meeting: null,
    days_since_latest: null,
    next_meeting: { id: "m9", title: "주간 회의", date: "2026-12-03" },
    risk: { overall: { level: "MEDIUM", label: "보통", reason: "" }, open: 2, top: [{ id: "r1", type_label: "일정 지연", level: "MEDIUM", level_label: "보통", summary: "A" }] },
    wbs: null,
    deliverables: { total: 2, overdue: 1, missing: 0, required_done: 0, required_total: 1 },
    trace: { requirements: 0, counted: 0, development_rate: null, no_development: 0, proposed_links: 0 },
    quality: { coverage: null, pass_rate: null, counted: 0, open_defects: 1, critical_open: 0, cases: 0 },
    issues: { open: 0, repeated_unresolved: 0, top: [] },
    ...over,
  }) as PortfolioRow;

const portfolio = (rows: PortfolioRow[]): Portfolio => ({ today: "2026-11-30", summary: {} as Portfolio["summary"], projects: rows });
const dash = (o: Partial<NonNullable<DashboardSummary["overview"]>> = {}): DashboardSummary =>
  ({ overview: { overdue_tasks: 3, pending: { workflow_steps: 0, draft_reports: 2, failed_workflows: 0 }, ...o } }) as DashboardSummary;

describe("requiredActions", () => {
  it("lists only counts above zero, most urgent first, summing active projects only", () => {
    const rows = requiredActions(dash(), portfolio([row(), row({ id: "p2", status: "ARCHIVED", tasks: { total: 1, open: 1, overdue: 0, unassigned_open: 9 } })]));
    expect(rows.map((r) => [r.key, r.count])).toEqual([
      ["overdue", 3],
      ["deliv", 1],
      ["unassigned", 2],
      ["drafts", 2],
    ]);
  });
  it("is empty when nothing waits", () => {
    expect(requiredActions(dash({ overdue_tasks: 0, pending: { workflow_steps: 0, draft_reports: 0, failed_workflows: 0 } }), null)).toEqual([]);
  });
});

describe("upcoming", () => {
  it("keeps future dates only, soonest first, and flags a WBS slip", () => {
    const r = row({ wbs: { progress: 30, tasks: 5, done: 1, overdue: 0, behind: 0, chain: 0, expected_end: "2026-12-20", project_slip_days: 5, baseline_set: true } });
    const past = row({ id: "p3", next_meeting: { id: "old", title: "지난 회의", date: "2026-11-01" }, period: null });
    const out = upcoming(portfolio([r, past]), "2026-11-30");
    expect(out.map((u) => u.date)).toEqual(["2026-12-03", "2026-12-15", "2026-12-20"]);
    expect(out[2]).toMatchObject({ tone: "danger", href: "/projects/p1?tab=wbs" });
  });
});

describe("topRisks / projectProgress", () => {
  it("groups identical signals of a project with a count", () => {
    const same = { type_label: "담당자 미정", level: "MEDIUM", level_label: "보통", summary: "담당자가 정해지지 않은 채 5일이 지났습니다." };
    const a = row({ risk: { overall: { level: "MEDIUM", label: "", reason: "" }, open: 3, top: [{ id: "a", ...same }, { id: "b", ...same }, { id: "c", ...same, level: "HIGH", level_label: "높음" }] } });
    expect(topRisks(portfolio([a])).map((r) => [r.level, r.count])).toEqual([["HIGH", 1], ["MEDIUM", 2]]);
  });
  it("orders risks HIGH → LOW", () => {
    const a = row({ risk: { overall: { level: "HIGH", label: "", reason: "" }, open: 2, top: [{ id: "x", type_label: "", level: "LOW", level_label: "낮음", summary: "" }, { id: "y", type_label: "", level: "HIGH", level_label: "높음", summary: "" }] } });
    expect(topRisks(portfolio([a])).map((r) => r.id)).toEqual(["y", "x"]);
  });
  it("prefers WBS progress, falls back to task completion, else unknown", () => {
    expect(projectProgress(row({ wbs: { progress: 55, tasks: 3, done: 1, overdue: 0, behind: 0, chain: 0, expected_end: null, project_slip_days: 0, baseline_set: false } }))).toEqual({ value: 55, basis: "WBS" });
    expect(projectProgress(row())).toEqual({ value: 40, basis: "업무" });
    expect(projectProgress(row({ completion_rate: null }))).toEqual({ value: null, basis: null });
    expect([percent(0.318), percent(1), percent(null)]).toEqual([32, 100, null]);
  });
});
