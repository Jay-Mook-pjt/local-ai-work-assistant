import { describe, expect, it } from "vitest";
import { addAddress, insertSummary } from "./mail";

describe("addAddress", () => {
  it("appends once, case-insensitively", () => {
    expect(addAddress("", "a@x.com")).toBe("a@x.com");
    expect(addAddress("a@x.com, b@x.com", "A@X.com")).toBe("a@x.com, b@x.com");
    expect(addAddress("a@x.com;", "c@x.com")).toBe("a@x.com, c@x.com");
  });
});

describe("insertSummary", () => {
  const body = "안녕하세요.\n\n프로젝트 현황을 공유드립니다.\n감사합니다.";
  it("goes after the greeting", () => {
    expect(insertSummary(body, "요약 문장.", null)).toBe("안녕하세요.\n\n요약 문장.\n\n프로젝트 현황을 공유드립니다.\n감사합니다.");
  });
  it("replaces the previous summary instead of stacking", () => {
    const once = insertSummary(body, "첫 요약.", null);
    expect(insertSummary(once, "새 요약.", "첫 요약.")).toBe("안녕하세요.\n\n새 요약.\n\n프로젝트 현황을 공유드립니다.\n감사합니다.");
  });
  it("goes first when there is no greeting", () => {
    expect(insertSummary("본문", "요약.", null)).toBe("요약.\n\n본문");
  });
});
