import { describe, expect, it } from "vitest";
import { addSection, moveSection, nextCustomKey, templateProblems } from "@/lib/reportTemplate";

const s = (key: string, title = key, guide: string | null = null) => ({ key, title, guide });

describe("report template helpers", () => {
  it("picks the first free custom key", () => {
    expect(nextCustomKey([])).toBe("custom_1");
    expect(nextCustomKey([s("custom_1"), s("custom_3")])).toBe("custom_2");
  });
  it("adds a section once and caps at 15", () => {
    expect(addSection([s("a")], "a", "A")).toHaveLength(1);
    expect(addSection([s("a")], "b", "B").map((x) => x.key)).toEqual(["a", "b"]);
    const full = Array.from({ length: 15 }, (_, i) => s(`k${i}`));
    expect(addSection(full, "x", "X")).toHaveLength(15);
  });
  it("moves within bounds", () => {
    expect(moveSection([s("a"), s("b"), s("c")], 2, -1).map((x) => x.key)).toEqual(["a", "c", "b"]);
    expect(moveSection([s("a"), s("b")], 0, -1).map((x) => x.key)).toEqual(["a", "b"]);
  });
  it("reports what the server would refuse", () => {
    expect(templateProblems("", [s("a")])).toContain("템플릿 이름을 입력하세요.");
    expect(templateProblems("T", [s("custom_1", "고객 확인")])).toEqual(["추가 섹션 ‘고객 확인’에는 무엇을 쓸지 작성 지침을 적으세요."]);
    expect(templateProblems("T", [s("custom_1", "고객 확인", "세 줄")])).toEqual([]);
    expect(templateProblems("T", [s("a", " ")])).toEqual(["섹션 제목을 입력하세요."]);
  });
});
