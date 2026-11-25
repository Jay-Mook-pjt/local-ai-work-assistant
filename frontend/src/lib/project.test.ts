import { describe, expect, it } from "vitest";
import { EMPTY_PROJECT, canConfirmDelete, isOpenTask, validateProject } from "@/lib/project";

describe("project helpers", () => {
  it("validates required fields, code format and date order", () => {
    expect(validateProject(EMPTY_PROJECT)).toEqual({ name: "프로젝트명을 입력하세요.", project_code: expect.any(String) });
    const ok = { ...EMPTY_PROJECT, name: "방카", project_code: "BANCA-01" };
    expect(validateProject(ok)).toEqual({});
    for (const bad of ["한글", "-x", "a b", "../x", "x".repeat(51)]) expect(validateProject({ ...ok, project_code: bad }).project_code).toBeDefined();
    expect(validateProject({ ...ok, start_date: "2026-12-01", end_date: "2026-11-01" }).end_date).toBeDefined();
    expect(validateProject({ ...ok, start_date: "2026-11-01", end_date: "2026-11-01" })).toEqual({});
  });

  it("requires the exact project code to delete", () => {
    expect(canConfirmDelete("", "BANCA-01")).toBe(false);
    expect(canConfirmDelete("banca-01", "BANCA-01")).toBe(false);
    expect(canConfirmDelete(" BANCA-01 ", "BANCA-01")).toBe(true);
  });

  it("treats DONE / COMPLETED / CANCELLED as closed", () => {
    expect(["PENDING", "IN_PROGRESS", "DELAYED", "ON_HOLD", "UNKNOWN"].every((s) => isOpenTask(s as never))).toBe(true);
    expect(["DONE", "COMPLETED", "CANCELLED"].some((s) => isOpenTask(s as never))).toBe(false);
  });
});
