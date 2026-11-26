import { describe, expect, it } from "vitest";
import { impactSummary, relationOptions } from "@/lib/req";
import type { TraceRules } from "@/types/req";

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
