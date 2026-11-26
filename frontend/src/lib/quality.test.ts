import { describe, expect, it } from "vitest";
import { countsText, parseSteps, rate, segments } from "@/lib/quality";

const c = (PASS: number, FAIL: number, BLOCKED: number, NOT_RUN: number) => ({ PASS, FAIL, BLOCKED, NOT_RUN, total: PASS + FAIL + BLOCKED + NOT_RUN });

describe("quality helpers", () => {
  it("formats rates", () => {
    expect(rate(0.667)).toBe("67%");
    expect(rate(0)).toBe("0%");
    expect(rate(null)).toBe("-");
  });
  it("summarises run counts without zeros", () => {
    expect(countsText(c(3, 1, 0, 2))).toBe("통과 3 · 실패 1 · 미실행 2");
    expect(countsText(c(0, 0, 0, 0))).toBe("케이스 없음");
  });
  it("builds bar segments that add up to 100", () => {
    const s = segments(c(1, 1, 1, 0));
    expect(s.reduce((a, b) => a + b.pct, 0)).toBe(100);
    expect(s.map((x) => x.key)).toEqual(["PASS", "FAIL", "BLOCKED"]);
    expect(segments(c(2, 0, 0, 0))).toEqual([{ key: "PASS", pct: 100 }]);
    expect(segments(c(0, 0, 0, 0))).toEqual([]);
    const odd = segments(c(1, 0, 0, 2));
    expect(odd.reduce((a, b) => a + b.pct, 0)).toBe(100);
  });
  it("parses steps one per line", () => {
    expect(parseSteps(" 로그인 \n\n 조회\n")).toEqual(["로그인", "조회"]);
  });
});
