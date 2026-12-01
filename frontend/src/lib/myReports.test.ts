import { describe, expect, it } from "vitest";
import { periodOf } from "./myReports";

describe("personal report period", () => {
  it("is the day for a daily report and Monday–Sunday for a weekly one", () => {
    expect(periodOf("DAILY_PERSONAL", "2026-12-01")).toEqual({ period_start: "2026-12-01", period_end: "2026-12-01" });
    expect(periodOf("WEEKLY_PERSONAL", "2026-12-01")).toEqual({ period_start: "2026-11-30", period_end: "2026-12-06" }); // Tuesday
    expect(periodOf("WEEKLY_PERSONAL", "2026-12-06")).toEqual({ period_start: "2026-11-30", period_end: "2026-12-06" }); // Sunday
  });
});
