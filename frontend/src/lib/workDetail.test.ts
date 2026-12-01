import { describe, expect, it } from "vitest";
import type { WorkLink } from "@/types/work";
import { groupLinks, isWorkKind, logError } from "./workDetail";

const link = (type: WorkLink["other"]["type"], label: string, approval_status: WorkLink["approval_status"] = "CONFIRMED") =>
  ({ id: label, relation: "RELATED_TO", relation_label: "관련", direction: "out", origin: "USER", approval_status, editable: true, created_by: null, note: null,
     other: { type, id: label, label, date: null, type_label: type, href: null } }) as WorkLink;

describe("work detail", () => {
  it("groups links, confirmed first, without rejected ones or empty groups", () => {
    const g = groupLinks([link("DOCUMENT", "설계서", "PROPOSED"), link("REQUIREMENT", "REQ-1"), link("DELIVERABLE", "산출물"), link("MEETING", "거절", "REJECTED")]);
    expect(g.map((x) => [x.key, x.items.map((i) => i.other.label)])).toEqual([
      ["req", ["REQ-1"]],
      ["doc", ["산출물", "설계서"]],
    ]);
  });

  it("checks a work log like the backend", () => {
    expect(logError("COMMENT", "  ", "")).toBe("내용을 적으세요.");
    expect(logError("COMMENT", "좋아요", "")).toBeNull();
    expect(logError("CODE_REF", "", "")).toMatch(/코드 경로를 적으세요/);
    expect(logError("CODE_REF", "", "https://x/y")).toMatch(/URL/);
    expect(logError("CODE_REF", "", "src/a.py:3")).toBeNull();
    expect(logError("WORK", "x".repeat(4001), "")).toMatch(/4000자/);
  });

  it("accepts only the four work kinds in the URL", () => {
    expect(["WBS", "TASK", "DEFECT", "TEST", "REQUIREMENT", "wbs"].filter(isWorkKind)).toEqual(["WBS", "TASK", "DEFECT", "TEST"]);
  });
});
