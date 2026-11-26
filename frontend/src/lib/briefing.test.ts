import { describe, expect, it } from "vitest";
import { citedRefs, isEmptyBriefing } from "@/lib/briefing";

const sec = (items: { text: string; refs: string[] }[]) => ({ title: "t", items });

describe("briefing helpers", () => {
  it("orders cited refs: AI first, then sections in display order, no duplicates", () => {
    const b = {
      content: {
        sections: { recent_meetings: sec([{ text: "a", refs: ["S1"] }]), overdue_tasks: sec([{ text: "b", refs: ["S3", "S1"] }]), extra: sec([{ text: "c", refs: ["S9"] }]) },
        ai: { questions: [{ text: "q", refs: ["S2"] }], agenda: [] },
      },
    };
    expect(citedRefs(b)).toEqual(["S2", "S3", "S1", "S9"]);
  });
  it("detects an empty briefing", () => {
    expect(isEmptyBriefing({ content: null })).toBe(true);
    expect(isEmptyBriefing({ content: { sections: { a: sec([]) }, ai: null } })).toBe(true);
    expect(isEmptyBriefing({ content: { sections: { a: sec([]) }, ai: { questions: [{ text: "q", refs: ["S1"] }], agenda: [] } } })).toBe(false);
  });
});
