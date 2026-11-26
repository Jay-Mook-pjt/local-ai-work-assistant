import { describe, expect, it } from "vitest";
import { PROJECT_STATUS_LABEL } from "@/lib/project";
import { can, historyLine, pct, phaseDateError, scheduleGap } from "@/lib/si";
import type { OrgHistory } from "@/types/si";

const h = (o: Partial<OrgHistory>): OrgHistory => ({
  id: "1", target_type: "PROJECT_MEMBER", target_id: "m1", field: "project_role", old_value: "PL", new_value: "MEMBER", changed_by: "a", source: "USER", at: "2026-11-26T00:00:00Z", ...o,
});

describe("si helpers", () => {
  it("formats percentages", () => {
    expect(pct(0.456)).toBe("46%");
    expect(pct(0)).toBe("0%");
    expect(pct(null)).toBe("-");
  });

  it("compares completion with elapsed time", () => {
    const period = (r: number | null) => ({ start: "", end: "", total_days: 10, elapsed_days: 5, remaining_days: 5, elapsed_rate: r });
    expect(scheduleGap({ completion_rate: 0.2, period: period(0.5) })).toBe("기간 대비 30%p 뒤처짐");
    expect(scheduleGap({ completion_rate: 0.7, period: period(0.5) })).toBe("기간보다 20%p 앞섬");
    expect(scheduleGap({ completion_rate: 0.45, period: period(0.5) })).toBe("기간과 비슷");
    expect(scheduleGap({ completion_rate: null, period: period(0.5) })).toBeNull();
    expect(scheduleGap({ completion_rate: 0.5, period: null })).toBeNull();
  });

  it("checks phase dates and permissions", () => {
    expect(phaseDateError("2026-12-02", "2026-12-01", "계획")).toBe("계획 시작일이 종료일보다 늦습니다.");
    expect(phaseDateError("2026-12-01", "2026-12-01", "계획")).toBeNull();
    expect(phaseDateError(null, "2026-12-01", "계획")).toBeNull();
    expect(can(["project.view"], "project.edit")).toBe(false);
    expect(can(undefined, "project.view")).toBe(false);
  });

  it("describes history rows in words", () => {
    expect(historyLine(h({}), { m1: "kim" })).toBe("구성원 kim · 역할: PL → 구성원");
    expect(historyLine(h({ old_value: null, new_value: "PM" }))).toBe("구성원 추가 · 역할: PM");
    expect(historyLine(h({ field: "left_at", old_value: null, new_value: "2026-11-26T01:00:00" }))).toBe("구성원 제외");
    expect(historyLine(h({ field: "left_at", old_value: "2026-11-26T01:00:00", new_value: null }))).toBe("구성원 다시 참여");
    expect(historyLine(h({ target_type: "PROJECT", field: "status", old_value: "PLANNED", new_value: "COMPLETED" }))).toBe(`프로젝트 · 상태: ${PROJECT_STATUS_LABEL.PLANNED} → ${PROJECT_STATUS_LABEL.COMPLETED}`);
    expect(historyLine(h({ target_type: "PROJECT_PHASE", field: "deleted_at", old_value: null, new_value: "x" }), { m1: "안정화" })).toBe("단계 안정화 삭제");
    expect(historyLine(h({ target_type: "PROJECT_PHASE", field: "name", old_value: null, new_value: "분석" }), { m1: "분석" })).toBe("단계 추가: 분석");
    expect(historyLine(h({ target_type: "PROJECT_PHASE", field: "name", old_value: "분석", new_value: "요구 분석" }), { m1: "요구 분석" })).toBe("단계 요구 분석 · 이름: 분석 → 요구 분석");
    expect(historyLine(h({ target_type: "PROJECT", field: "closed_at", old_value: "2026-11-26T03:00:00", new_value: null }))).toBe("프로젝트 · 종료일: 2026-11-26 → 없음");
  });
});
