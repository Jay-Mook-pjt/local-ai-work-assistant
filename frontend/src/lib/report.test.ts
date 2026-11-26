import { describe, expect, it } from "vitest";
import { defaultPreset, presetPeriod, sameSections } from "./report";

describe("presetPeriod", () => {
  const wed = new Date(2026, 10, 25); // Wed 2026-11-25
  it("weeks run Monday to Sunday", () => {
    expect(presetPeriod("this_week", wed)).toEqual(["2026-11-23", "2026-11-29"]);
    expect(presetPeriod("last_week", wed)).toEqual(["2026-11-16", "2026-11-22"]);
    expect(presetPeriod("this_week", new Date(2026, 10, 29))).toEqual(["2026-11-23", "2026-11-29"]); // Sunday
  });
  it("months, including the year boundary", () => {
    expect(presetPeriod("this_month", wed)).toEqual(["2026-11-01", "2026-11-30"]);
    expect(presetPeriod("last_month", new Date(2027, 0, 10))).toEqual(["2026-12-01", "2026-12-31"]);
  });
  it("default per kind", () => {
    expect(defaultPreset("WEEKLY")).toBe("this_week");
    expect(defaultPreset("MONTHLY")).toBe("this_month");
    expect(defaultPreset("PROJECT")).toBeNull();
  });
});

describe("sameSections", () => {
  it("ignores surrounding whitespace only", () => {
    const a = [{ key: "s", title: "요약", body: "- 내용 [S1]" }];
    expect(sameSections(a, [{ key: "s", title: "요약", body: "- 내용 [S1]\n" }])).toBe(true);
    expect(sameSections(a, [{ key: "s", title: "요약", body: "- 다른 내용 [S1]" }])).toBe(false);
  });
});
