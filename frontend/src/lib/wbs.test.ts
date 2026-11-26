import { describe, expect, it } from "vitest";
import { addDays, dayDiff, depEnds, depPath, ganttRange, lagText, md, moveTarget, visibleItems, weekday } from "@/lib/wbs";
import type { WbsItem } from "@/types/wbs";

const item = (id: string, parent_id: string | null, o: Partial<WbsItem> = {}): WbsItem =>
  ({ id, parent_id, kind: "TASK", planned_start: null, planned_end: null, baseline_start: null, baseline_end: null, actual_start: null, actual_end: null,
     expected_start: null, expected_end: null, ...o }) as WbsItem;

// tree order: A(A1, A2), B, M(milestone)
const items = [item("A", null), item("A1", "A"), item("A2", "A"), item("B", null), item("M", null, { kind: "MILESTONE" })];

describe("wbs helpers", () => {
  it("does date math in whole days (no time-zone drift)", () => {
    expect(dayDiff("2026-12-01", "2026-12-31")).toBe(30);
    expect(dayDiff("2026-03-28", "2026-03-30")).toBe(2);
    expect(addDays("2026-12-30", 3)).toBe("2027-01-02");
    expect(weekday("2026-11-30")).toBe(0); // Monday
    expect(weekday("2026-12-06")).toBe(6); // Sunday
    expect(md("2026-01-05")).toBe("1/5");
  });

  it("hides the descendants of collapsed summaries", () => {
    expect(visibleItems(items, new Set(["A"])).map((x) => x.id)).toEqual(["A", "B", "M"]);
    expect(visibleItems(items, new Set()).length).toBe(5);
  });

  it("computes move targets", () => {
    expect(moveTarget(items, items[0], "up")).toBeNull();
    expect(moveTarget(items, items[3], "up")).toEqual({ parent_id: null, position: 0 });
    expect(moveTarget(items, items[1], "down")).toEqual({ parent_id: "A", position: 1 });
    expect(moveTarget(items, items[2], "down")).toBeNull();
    expect(moveTarget(items, items[3], "indent")).toEqual({ parent_id: "A", position: null });
    expect(moveTarget(items, items[1], "indent")).toBeNull(); // no previous sibling
    expect(moveTarget(items, item("X", null), "indent")).toBeNull();
    const afterMilestone = [...items, item("C", null)];
    expect(moveTarget(afterMilestone, afterMilestone[5], "indent")).toBeNull(); // nothing goes under a milestone
    expect(moveTarget(items, items[2], "outdent")).toEqual({ parent_id: null, position: 1 }); // right after A
    expect(moveTarget(items, items[3], "outdent")).toBeNull();
  });

  it("finds the drawing range", () => {
    const xs = [item("a", null, { planned_start: "2026-12-05", planned_end: "2026-12-10", expected_end: "2026-12-14" })];
    expect(ganttRange(xs, "2026-12-01")).toEqual({ start: "2026-11-29", days: dayDiff("2026-11-29", "2026-12-14") + 5 });
    expect(ganttRange([item("b", null)], "2026-12-01")).toBeNull();
  });

  it("draws dependency arrows", () => {
    expect(depPath(10, 5, 50, 25)).toBe("M10,5 H18 V25 H50");
    expect(depPath(50, 5, 20, 25)).toBe("M50,5 H58 V17 H12 V25 H20"); // target to the left: go around
    expect(depEnds("FS")).toEqual({ from: "end", to: "start" });
    expect(depEnds("SF")).toEqual({ from: "start", to: "end" });
    expect([lagText(0), lagText(2), lagText(-1)]).toEqual(["", " +2일", " -1일"]);
  });
});
