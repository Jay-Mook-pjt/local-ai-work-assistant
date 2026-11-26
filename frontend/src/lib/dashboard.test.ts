import { describe, expect, it } from "vitest";
import { completionRate, progressSegments } from "./dashboard";
import type { ProjectProgress } from "@/types/meeting";

const p = (done: number, prog: number, todo: number, over: number): ProjectProgress => ({
  id: "p", name: "P", project_code: "P", status: "IN_PROGRESS", tasks_total: done + prog + todo + over, tasks_done: done, tasks_in_progress: prog,
  tasks_todo: todo, tasks_overdue: over, open_issues: 0, meetings: 0, last_meeting_date: null,
});

describe("progressSegments", () => {
  it("percentages always add up to 100 and empty parts are dropped", () => {
    const s = progressSegments(p(1, 1, 1, 0));
    expect(s.map((x) => x.key)).toEqual(["done", "in_progress", "todo"]);
    expect(s.reduce((a, b) => a + b.pct, 0)).toBe(100);
    expect(progressSegments(p(2, 3, 5, 7)).reduce((a, b) => a + b.pct, 0)).toBe(100);
  });
  it("no tasks → no bar", () => {
    expect(progressSegments(p(0, 0, 0, 0))).toEqual([]);
    expect(completionRate(p(0, 0, 0, 0))).toBe(0);
  });
  it("completion rate counts done tasks", () => {
    expect(completionRate(p(1, 1, 1, 1))).toBe(25);
  });
});
