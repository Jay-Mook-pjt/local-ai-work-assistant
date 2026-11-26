import { describe, expect, it } from "vitest";
import { sameThresholds, thresholdError, thresholdsError, valueLine } from "@/lib/risk";
import { risksQuery } from "@/services/risks";
import type { RiskThresholdValues } from "@/types/risk";

const lv = (low: number, medium: number, high: number, enabled = true) => ({ enabled, low, medium, high });
const values = (): RiskThresholdValues => ({
  min_meetings: 2,
  REPEATED_ISSUE: lv(2, 3, 4),
  REPEATED_RESCHEDULE: lv(2, 3, 4),
  LONG_OPEN: lv(14, 30, 60),
  SCHEDULE_DELAY: lv(1, 7, 14),
  DELIVERABLE_OVERDUE: lv(1, 7, 14),
  DELIVERABLE_MISSING: lv(0, 14, 30),
  TRACE_GAP: lv(7, 14, 30),
  NO_ASSIGNEE: lv(0, 7, 14),
  LONG_UNDECIDED: lv(14, 30, 60),
  REPEATED_DELAY: lv(3, 4, 5),
  CONFLICTING_REQUIREMENT: lv(0, 7, 14),
});
const labels = { REPEATED_ISSUE: "동일 이슈 반복" } as Record<keyof Omit<RiskThresholdValues, "min_meetings">, string>;

describe("risk thresholds", () => {
  it("accepts the defaults and rejects bad values", () => {
    expect(thresholdsError(values(), labels)).toBeNull();
    expect(thresholdError("LONG_OPEN", lv(30, 14, 60), "장기 미완료")).toContain("순서");
    expect(thresholdError("REPEATED_ISSUE", lv(1, 3, 4), "동일 이슈 반복")).toContain("2회 이상");
    expect(thresholdError("LONG_OPEN", lv(0, 1, 400), "x")).toContain("0~365");
    expect(thresholdError("LONG_OPEN", lv(1.5, 2, 3), "x")).toContain("정수");
    expect(thresholdsError({ ...values(), min_meetings: 0 }, labels)).toContain("최소 회의 수");
    expect(thresholdsError({ ...values(), REPEATED_ISSUE: lv(1, 2, 3) }, labels)).toContain("동일 이슈 반복");
  });

  it("compares settings", () => {
    expect(sameThresholds(values(), values())).toBe(true);
    expect(sameThresholds(values(), { ...values(), NO_ASSIGNEE: lv(0, 7, 14, false) })).toBe(false);
    expect(sameThresholds(values(), { ...values(), min_meetings: 3 })).toBe(false);
  });
});

describe("risk display", () => {
  it("shows the value with its thresholds", () => {
    expect(valueLine({ value: 23, unit: "일", measure: "처음 언급 후 지난 날", threshold: { low: 14, medium: 30, high: 60 } })).toBe(
      "처음 언급 후 지난 날 23일 (기준: 낮음 14 · 보통 30 · 높음 60일)",
    );
    expect(valueLine({ value: 3, unit: "회", measure: "언급된 회의 수", threshold: {} })).toBe("언급된 회의 수 3회");
  });

  it("builds the list query", () => {
    expect(risksQuery({})).toBe("");
    expect(risksQuery({ status: "OPEN" })).toBe("");
    expect(risksQuery({ status: "DISMISSED", type: "LONG_OPEN" })).toBe("?status=DISMISSED&type=LONG_OPEN");
  });
});
