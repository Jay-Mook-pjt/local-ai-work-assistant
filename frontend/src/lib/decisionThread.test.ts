import { describe, expect, it } from "vitest";
import { valueTrail } from "@/lib/decisionThread";
import { threadQuery } from "@/services/decisionThreads";

describe("decision threads", () => {
  it("summarises the value trail", () => {
    const v = (d: string[]) => ({ values: { date: d, week: [], num: [], neg: [] } });
    expect(valueTrail([v(["11/20"]), v(["11/25"]), v(["11/25"]), v(["12/3"])])).toBe("11월 20일 → 11월 25일 → 12월 3일");
    expect(valueTrail([v(["11/20"])])).toBeNull();
    expect(valueTrail([{ values: { num: ["2주"] } }, { values: { num: ["3주"] } }])).toBe("2주 → 3주");
  });
  it("builds the query", () => {
    expect(threadQuery({})).toBe("");
    expect(threadQuery({ state: "CONFLICT", q: " 오픈 ", changed_only: true })).toBe("?state=CONFLICT&q=%EC%98%A4%ED%94%88&changed_only=true");
  });
});
