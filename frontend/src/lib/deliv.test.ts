import { describe, expect, it } from "vitest";
import { dueText, fileSize } from "@/lib/deliv";

describe("deliv helpers", () => {
  it("describes the due date", () => {
    const base = { overdue: false, days_overdue: 0, status: "WRITING" as const };
    expect(dueText({ ...base, due_date: null }, "2026-11-26")).toBe("-");
    expect(dueText({ ...base, due_date: "2026-11-28" }, "2026-11-26")).toBe("11/28 (D-2)");
    expect(dueText({ ...base, due_date: "2026-11-26" }, "2026-11-26")).toBe("11/26 (오늘)");
    expect(dueText({ ...base, due_date: "2026-11-20", overdue: true, days_overdue: 6 }, "2026-11-26")).toBe("11/20 (6일 지남)");
    expect(dueText({ ...base, due_date: "2026-11-20", status: "SUBMITTED" }, "2026-11-26")).toBe("11/20");
    expect(dueText({ ...base, due_date: "2027-01-02" }, "2026-12-30")).toBe("1/2 (D-3)");
  });

  it("formats file sizes", () => {
    expect([fileSize(500), fileSize(2048), fileSize(3 * 1024 * 1024)]).toEqual(["500B", "2KB", "3.0MB"]);
  });
});
