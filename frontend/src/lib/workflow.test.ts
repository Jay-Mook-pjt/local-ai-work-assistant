import { describe, expect, it } from "vitest";
import { isActive, stepActions } from "./workflow";

describe("stepActions", () => {
  it("approval steps can be approved or rejected only while waiting", () => {
    expect(stepActions("APPROVAL", "WAITING", false)).toEqual(["approve", "reject"]);
    expect(stepActions("APPROVAL", "DONE", false)).toEqual([]);
  });
  it("only skippable person/job steps can be skipped", () => {
    expect(stepActions("USER", "WAITING", true)).toEqual(["skip"]);
    expect(stepActions("WAIT", "WAITING", false)).toEqual([]);
    expect(stepActions("AUTO", "FAILED", false)).toEqual([]);
  });
});

describe("isActive", () => {
  it("running and waiting runs are active", () => {
    expect(isActive("RUNNING")).toBe(true);
    expect(isActive("WAITING")).toBe(true);
    expect(isActive("FAILED")).toBe(false);
  });
});
