import { describe, expect, it } from "vitest";
import { highlight, meetingHitHref, validateDocument } from "./knowledge";

describe("validateDocument", () => {
  it("accepts supported types within the size limit", () => {
    expect(validateDocument({ name: "계획.PDF", size: 1000 })).toBeNull();
    expect(validateDocument({ name: "a.md", size: 1 })).toBeNull();
  });
  it("rejects other types, empty and oversized files", () => {
    expect(validateDocument({ name: "a.hwp", size: 10 })).toMatch("지원하지 않는 형식");
    expect(validateDocument({ name: "noext", size: 10 })).toMatch("지원하지 않는 형식");
    expect(validateDocument({ name: "a.txt", size: 0 })).toBe("빈 파일입니다.");
    expect(validateDocument({ name: "a.pdf", size: 51 * 1024 * 1024 })).toMatch("50MB");
  });
});

describe("highlight", () => {
  it("marks matched words, case-insensitive, regex-safe", () => {
    expect(highlight("CheckMATE 재검증을 마칩니다", ["checkmate", "재검증"])).toEqual([
      { text: "CheckMATE", hit: true },
      { text: " ", hit: false },
      { text: "재검증", hit: true },
      { text: "을 마칩니다", hit: false },
    ]);
    expect(highlight("a+b (c)", ["a+b", "(c)"]).filter((p) => p.hit).map((p) => p.text)).toEqual(["a+b", "(c)"]);
    expect(highlight("원문", [])).toEqual([{ text: "원문", hit: false }]);
  });
  it("never produces markup (text is rendered as text)", () => {
    const parts = highlight("<script>x</script> 반올림", ["반올림"]);
    expect(parts.map((p) => p.text).join("")).toBe("<script>x</script> 반올림");
  });
});

describe("meetingHitHref", () => {
  it("links transcript times and falls back to the meeting", () => {
    expect(meetingHitHref({ meeting_id: "ab", source_type: "TRANSCRIPT", timestamp: "00:01:30" })).toBe("/meetings/ab?ts=00:01:30");
    expect(meetingHitHref({ meeting_id: "ab", source_type: "DECISION", timestamp: "미확인" })).toBe("/meetings/ab");
    expect(meetingHitHref({ meeting_id: "ab", source_type: "DECISION", timestamp: "00:05:00" })).toBe("/meetings/ab");
  });
});
