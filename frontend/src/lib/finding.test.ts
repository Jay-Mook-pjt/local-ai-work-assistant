import { describe, expect, it } from "vitest";
import { byAttention } from "@/lib/finding";
import { findingsQuery } from "@/services/findings";

describe("findings", () => {
  it("orders by attention, stable inside a type", () => {
    const xs = [
      { finding_type: "NEW" as const, n: 1 },
      { finding_type: "CONFLICT" as const, n: 2 },
      { finding_type: "NEW" as const, n: 3 },
      { finding_type: "NEEDS_CONFIRMATION" as const, n: 4 },
    ];
    expect(byAttention(xs).map((x) => x.n)).toEqual([2, 4, 1, 3]);
  });
  it("builds the query string without empty values", () => {
    expect(findingsQuery({})).toBe("");
    expect(findingsQuery({ type: "CONFLICT", q: " 오픈일 ", aspect: undefined })).toBe("?type=CONFLICT&q=%EC%98%A4%ED%94%88%EC%9D%BC");
  });
});
