import { describe, expect, it } from "vitest";
import { newUserProblems, orgPath, parentChoices } from "@/lib/admin";
import type { Organization } from "@/types/admin";

const org = (id: string, parent_id: string | null = null, active = true): Organization => ({ id, name: id.toUpperCase(), code: null, parent_id, active, users: 0, created_at: "" });

describe("admin helpers", () => {
  it("checks a new account like the server", () => {
    expect(newUserProblems({ username: "홍길동", password: "12345678" })).toEqual([]);
    expect(newUserProblems({ username: "x", password: "12345678" })).toHaveLength(1);
    expect(newUserProblems({ username: "a b", password: "short", email: "nope" })).toHaveLength(3);
    expect(newUserProblems({ username: "kim.lee-1", password: "12345678", email: "a@b.co" })).toEqual([]);
  });
  it("offers no parent that would make a loop", () => {
    const orgs = [org("hq"), org("dev", "hq"), org("web", "dev"), org("old", null, false), org("ops", "hq")];
    expect(parentChoices(orgs, "dev").map((o) => o.id)).toEqual(["hq", "ops"]);
    expect(parentChoices(orgs, null).map((o) => o.id)).toEqual(["hq", "dev", "web", "ops"]);
  });
  it("shows the path and survives a loop", () => {
    const orgs = [org("hq"), org("dev", "hq"), org("a", "b"), org("b", "a")];
    expect(orgPath(orgs, "dev")).toBe("HQ › DEV");
    expect(orgPath(orgs, "a")).toBe("B › A");
    expect(orgPath(orgs, null)).toBe("");
  });
});
