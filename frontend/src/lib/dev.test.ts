import { describe, expect, it } from "vitest";
import { devError, parseList, splitCode } from "./dev";

describe("development support", () => {
  it("checks a request like the backend", () => {
    expect(devError("CODE_REVIEW", "봐 줘", "", false)).toBe("검토할 코드를 붙여 넣으세요.");
    expect(devError("ERROR_LOG", "", "  ", false)).toBe("분석할 오류 로그를 붙여 넣으세요.");
    expect(devError("CODE_DRAFT", "", "", false)).toBe("요청 내용을 적으세요.");
    expect(devError("TEST_CASES", "", "", true)).toBeNull(); // a linked work item is enough
    expect(devError("CODE_DRAFT", "x".repeat(2001), "", false)).toMatch(/2000자/);
  });

  it("parses a list of libraries", () => {
    expect(parseList("Lombok, lombok\n MapStruct ,,\n")).toEqual(["Lombok", "MapStruct"]);
  });

  it("splits code blocks out of a suggestion", () => {
    expect(splitCode("설명\n```java\nint a;\n```\n끝")).toEqual([
      { kind: "text", text: "설명\n" },
      { kind: "code", lang: "java", text: "int a;" },
      { kind: "text", text: "\n끝" },
    ]);
    expect(splitCode("```\nopen")).toEqual([{ kind: "code", lang: "", text: "open" }]);
    expect(splitCode("코드 없음")).toEqual([{ kind: "text", text: "코드 없음" }]);
  });
});
