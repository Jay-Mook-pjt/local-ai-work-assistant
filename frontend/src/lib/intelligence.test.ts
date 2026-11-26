import { describe, expect, it } from "vitest";
import { BASIS_LABEL, percent, remainingLabel } from "@/lib/intelligence";

describe("intelligence display", () => {
  it("formats rates and remaining days", () => {
    expect(percent(null)).toBe("-");
    expect(percent(0)).toBe("0%");
    expect(percent(0.333)).toBe("33%");
    expect(percent(1)).toBe("100%");
    expect(remainingLabel(12)).toBe("D-12");
    expect(remainingLabel(0)).toBe("D-day");
    expect(remainingLabel(-3)).toBe("종료 후 3일");
  });

  it("keeps record and AI apart", () => {
    expect(BASIS_LABEL.RECORD).toBe("기록 기준");
    expect(BASIS_LABEL.AI).toBe("AI 추정");
    expect(BASIS_LABEL.MINUTES).not.toBe(BASIS_LABEL.RECORD);
  });
});
