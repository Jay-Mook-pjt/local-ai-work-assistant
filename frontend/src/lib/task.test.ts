import { describe, expect, it } from "vitest";
import { historyValue } from "@/lib/task";

describe("task helpers", () => {
  it("shows stored codes in words", () => {
    expect(historyValue("status", "ON_HOLD")).toBe("보류");
    expect(historyValue("status", "DONE")).toBe("완료");
    expect(historyValue("priority", "URGENT")).toBe("긴급");
    expect(historyValue("due_date", null)).toBe("없음");
    expect(historyValue("assignee", "이지은")).toBe("이지은");
  });
});
