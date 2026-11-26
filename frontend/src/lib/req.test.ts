import { describe, expect, it } from "vitest";
import { drawable, impactSummary, layoutGraph, pctText, relationOptions } from "@/lib/req";
import type { TraceRules } from "@/types/req";
import type { GraphNode } from "@/types/trace";

const rules: TraceRules = {
  types: [
    { type: "REQUIREMENT", label: "요구사항", available: true },
    { type: "MEETING", label: "회의", available: true },
    { type: "WBS", label: "WBS", available: true },
    { type: "TASK", label: "업무", available: true },
    { type: "DELIVERABLE", label: "산출물", available: false },
  ],
  relations: [
    { relation: "DERIVED_FROM", label: "도출", pairs: [{ sources: ["REQUIREMENT"], targets: ["MEETING", "DELIVERABLE", "REQUIREMENT"] }, { sources: ["TASK"], targets: ["MEETING"] }] },
    { relation: "IMPLEMENTS", label: "구현", pairs: [{ sources: ["WBS", "TASK"], targets: ["REQUIREMENT"] }, { sources: ["TASK"], targets: ["WBS"] }] },
    { relation: "DISCUSSED_IN", label: "논의", pairs: [{ sources: ["REQUIREMENT", "TASK", "WBS"], targets: ["MEETING"] }] },
    { relation: "DEPENDS_ON", label: "의존", pairs: [{ sources: ["REQUIREMENT"], targets: ["REQUIREMENT"] }, { sources: ["WBS"], targets: ["WBS"] }] },
  ],
};

describe("req helpers", () => {
  it("offers only relations the source may start, with available target types", () => {
    expect(relationOptions(rules, "REQUIREMENT")).toEqual([
      { relation: "DERIVED_FROM", label: "도출", targets: ["MEETING", "REQUIREMENT"] }, // DELIVERABLE not available yet
      { relation: "DISCUSSED_IN", label: "논의", targets: ["MEETING"] },
      { relation: "DEPENDS_ON", label: "의존", targets: ["REQUIREMENT"] },
    ]);
  });

  it("leaves out links that the WBS screen manages", () => {
    const task = relationOptions(rules, "TASK").find((r) => r.relation === "IMPLEMENTS");
    expect(task?.targets).toEqual(["REQUIREMENT"]);
    expect(relationOptions(rules, "WBS").find((r) => r.relation === "DEPENDS_ON")).toBeUndefined();
  });

  it("summarises impact counts", () => {
    expect(impactSummary({ CONFIRMED: 2, PROPOSED: 3, SUPERSEDED: 1 })).toBe("확정 2 · 제안 3");
    expect(impactSummary({})).toBe("-");
    expect(impactSummary(undefined)).toBe("-");
  });
});


const node = (key: string, depth: number, type = "WBS", label = key): GraphNode => ({ key, depth, type: type as GraphNode["type"], id: key, label, date: null, type_label: type });

describe("graph layout", () => {
  it("puts each distance in its own column, sorted by type then label", () => {
    const { placed, width, height } = layoutGraph([node("r", 0, "REQUIREMENT"), node("b", 1, "WBS", "나"), node("a", 1, "WBS", "가"), node("m", 1, "MEETING")], 200, 40);
    const at = Object.fromEntries(placed.map((p) => [p.key, [p.x, p.y]]));
    expect(at).toEqual({ r: [0, 0], m: [200, 0], a: [200, 40], b: [200, 80] });
    expect([width, height]).toEqual([400, 120]);
  });

  it("drops edges to nodes that were cut", () => {
    const { placed } = layoutGraph([node("a", 0), node("b", 1)], 100, 30);
    const e = (s: string, t: string) => ({ source: s, target: t, relation: "IMPLEMENTS", relation_label: "구현", origin: "USER", approval_status: "CONFIRMED" as const, link_id: null });
    expect(drawable([e("a", "b"), e("a", "c")], placed).length).toBe(1);
    expect([pctText(0.667), pctText(null)]).toEqual(["67%", "-"]);
  });
});
