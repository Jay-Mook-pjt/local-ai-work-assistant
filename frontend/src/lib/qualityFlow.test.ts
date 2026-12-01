import { describe, expect, it } from "vitest";
import type { ExecItem } from "@/types/qualityFlow";
import { matchState, nextUndone, outcomeError } from "./qualityFlow";

const item = (id: string, done: boolean, status: "ACTIVE" | "DEPRECATED" = "ACTIVE") => ({ case: { id, status, deleted: false }, done }) as ExecItem;

describe("test execution", () => {
  it("finds the next case without a result, wrapping around and skipping retired cases", () => {
    const items = [item("a", false), item("b", true), item("c", false, "DEPRECATED"), item("d", false)];
    expect(nextUndone(items, "a")).toBe("d");
    expect(nextUndone(items, "d")).toBe("a");
    expect(nextUndone(items, null)).toBe("a");
    expect(nextUndone([item("a", true)], "a")).toBeNull();
  });

  it("needs a note for a failure or a block", () => {
    expect(outcomeError("PASS", "")).toBeNull();
    expect(outcomeError("FAIL", " ")).toMatch(/내용을 적으세요/);
    expect(outcomeError("BLOCKED", "환경 없음")).toBeNull();
  });

  it("filters coverage rows", () => {
    expect(matchState("FAIL", "GAP")).toBe(true);
    expect(matchState("PASS", "GAP")).toBe(false);
    expect(matchState("NO_TEST", "NO_TEST")).toBe(true);
    expect(matchState("PASS", "ALL")).toBe(true);
  });
});
