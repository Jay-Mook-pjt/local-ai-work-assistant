import { describe, expect, it } from "vitest";
import { DEFAULT_FILTER, applyTaskFilter, dueLabel, filterItems, weekEnd } from "./workspaceView";

describe("role dashboard display rules", () => {
  it("labels due dates", () => {
    expect(dueLabel(null, "2026-12-01")).toBeNull();
    expect(dueLabel("2026-11-29", "2026-12-01")).toEqual({ text: "2일 지남", tone: "danger" });
    expect(dueLabel("2026-12-01", "2026-12-01")).toEqual({ text: "오늘", tone: "warning" });
    expect(dueLabel("2026-12-03", "2026-12-01")).toEqual({ text: "D-2", tone: "warning" });
    expect(dueLabel("2026-12-10", "2026-12-01")).toEqual({ text: "D-9", tone: "muted" });
  });

  it("finds the end of the week (Sunday)", () => {
    expect(weekEnd("2026-12-01")).toBe("2026-12-06"); // Tuesday → Sunday
    expect(weekEnd("2026-12-06")).toBe("2026-12-06");
    expect(weekEnd("2026-12-07")).toBe("2026-12-13");
  });

  it("filters the work list", () => {
    const items = [
      { due: "2026-11-30", overdue: true, status: "IN_PROGRESS" },
      { due: "2026-12-04", overdue: false, status: "NOT_STARTED" },
      { due: null, overdue: false, status: "OPEN" },
    ];
    expect(filterItems(items, "all", "2026-12-01", "2026-12-06")).toHaveLength(3);
    expect(filterItems(items, "overdue", "2026-12-01", "2026-12-06")).toEqual([items[0]]);
    expect(filterItems(items, "week", "2026-12-01", "2026-12-06")).toEqual([items[1]]);
    expect(filterItems(items, "progress", "2026-12-01", "2026-12-06")).toEqual([items[0]]);
  });
});

describe("My Tasks filter", () => {
  const T = "2026-12-01";
  const items = [
    { title: "결제 API", project_code: "INS", column: "IN_PROGRESS", priority: null, kind: "WBS", due: "2026-11-30", overdue: true },
    { title: "PDF 깨짐", project_code: "INS", column: "REVIEW", priority: "HIGH", kind: "DEFECT", due: null, overdue: false },
    { title: "회의 정리", project_code: "AI", column: "TODO", priority: "LOW", kind: "TASK", due: "2026-12-01", overdue: false },
    { title: "끝난 일", project_code: "AI", column: "DONE", priority: "URGENT", kind: "TASK", due: "2026-11-20", overdue: false },
  ];
  const run = (f: Partial<typeof DEFAULT_FILTER>) => applyTaskFilter(items, { ...DEFAULT_FILTER, ...f }, T).map((i) => i.title);

  it("hides finished work by default and sorts overdue first", () => {
    expect(run({})).toEqual(["결제 API", "회의 정리", "PDF 깨짐"]);
    expect(run({ status: "all" })).toHaveLength(4);
    expect(run({ status: "DONE" })).toEqual(["끝난 일"]);
  });

  it("filters by priority, kind, due and text", () => {
    expect(run({ priority: "HIGH" })).toEqual(["PDF 깨짐"]);
    expect(run({ priority: "none" })).toEqual(["결제 API"]);
    expect(run({ kind: "TASK" })).toEqual(["회의 정리"]);
    expect(run({ due: "today" })).toEqual(["회의 정리"]);
    expect(run({ due: "overdue" })).toEqual(["결제 API"]);
    expect(run({ due: "none" })).toEqual(["PDF 깨짐"]);
    expect(run({ q: "ai" })).toEqual(["회의 정리"]); // project code too
  });

  it("sorts by priority, project or title", () => {
    expect(run({ sort: "priority" })).toEqual(["PDF 깨짐", "회의 정리", "결제 API"]);
    const byProject = run({ sort: "project" });
    expect(byProject[0]).toBe("회의 정리"); // AI before INS
    expect(new Set(byProject.slice(1))).toEqual(new Set(["PDF 깨짐", "결제 API"]));
    expect(run({ sort: "title" })[0]).toBe("결제 API"); // Korean order (가나다), Latin after
  });
});
