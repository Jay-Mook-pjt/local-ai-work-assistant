import { describe, expect, it } from "vitest";
import { ALL_NAV, NAV_FOOTER, NAV_GROUPS } from "@/components/layout/nav";
import type { Access, Workspace } from "@/types/si";
import { availableWorkspaces, menuPermissions, resolveWorkspace, visibleIn } from "./workspace";

const base: Access = { user_id: "u", username: "kim", system_role: "MEMBER", role_label: "구성원", can_create_project: false };
const proj = (workspace: Workspace) => ({ project_id: workspace, project_code: workspace, name: workspace, project_role: "MEMBER" as const, role_label: "", workspace });

describe("workspace rules", () => {
  const kim: Access = { ...base, projects: [proj("DEV"), proj("PL")], workspace: "PL" };

  it("offers the workspaces of the user's own roles (ADMIN: all)", () => {
    expect(availableWorkspaces(kim)).toEqual(["PL", "DEV"]);
    expect(availableWorkspaces({ ...base, system_role: "ADMIN", projects: [], workspace: "PM" })).toEqual(["PM", "PL", "DEV", "QA", "MEMBER"]);
    expect(availableWorkspaces(null)).toEqual([]);
  });

  it("uses the current project's role, else the default", () => {
    expect(resolveWorkspace(kim, null)).toEqual({ workspace: "PL", overridden: false });
    expect(resolveWorkspace({ ...kim, project_workspace: "DEV" }, null)).toEqual({ workspace: "DEV", overridden: false });
  });

  it("applies 'view as' only for a workspace the user has", () => {
    expect(resolveWorkspace(kim, "DEV")).toEqual({ workspace: "DEV", overridden: true });
    expect(resolveWorkspace(kim, "PM")).toEqual({ workspace: "PL", overridden: false }); // not one of kim's roles
    expect(resolveWorkspace(kim, "nonsense")).toEqual({ workspace: "PL", overridden: false });
    expect(resolveWorkspace({ ...kim, project_workspace: "DEV" }, "DEV")).toEqual({ workspace: "DEV", overridden: false });
  });
});

describe("menu per workspace", () => {
  const shown = (w: Workspace, admin = false) => [...NAV_GROUPS.flatMap((g) => visibleIn(g.items, w, admin)), ...visibleIn(NAV_FOOTER, w, admin)].map((i) => i.href);
  const LEAD_ONLY = ["/portfolio", "/decisions", "/reports", "/workflow", "/emails", "/history"];

  it("keeps every route that existed before PHASE 2, plus the personal screens (PHASE 4)", () => {
    const before = ["/dev", "/me", "/me/tasks", "/me/schedule", "/me/reports", "/", "/assistant", "/portfolio", "/projects", "/tasks", "/requirements", "/change-requests", "/deliverables", "/quality", "/meetings",
      "/decisions", "/issues", "/documents", "/reports", "/workflow", "/emails", "/history", "/settings", "/admin"];
    expect(new Set(ALL_NAV.map((i) => i.href))).toEqual(new Set(before));
  });

  it("PM and PL see the project-management screens; others do not", () => {
    for (const w of ["PM", "PL"] as Workspace[]) expect(shown(w)).toEqual(expect.arrayContaining(LEAD_ONLY));
    for (const w of ["DEV", "QA", "MEMBER"] as Workspace[]) {
      expect(shown(w).filter((h) => LEAD_ONLY.includes(h))).toEqual([]);
      expect(shown(w)).toEqual(expect.arrayContaining(["/", "/me", "/me/tasks", "/me/schedule", "/me/reports", "/tasks", "/requirements", "/quality", "/documents", "/meetings", "/assistant", "/settings"]));
    }
  });

  it("shows development support to PM, PL and developers (PHASE 6)", () => {
    for (const w of ["PM", "PL", "DEV"] as Workspace[]) expect(shown(w)).toContain("/dev");
    for (const w of ["QA", "MEMBER"] as Workspace[]) expect(shown(w)).not.toContain("/dev");
  });

  it("hides what the server says the user may do nowhere (assistant PHASE 1)", () => {
    const items = [...NAV_GROUPS.flatMap((g) => g.items), ...NAV_FOOTER];
    const lead = visibleIn(items, "PL", false, ["project.view", "ai.context", "myreport.create"]).map((i) => i.href);
    expect(lead).not.toContain("/reports"); // a PL workspace, but report.create in no project
    expect(lead).toEqual(expect.arrayContaining(["/dev", "/me/reports", "/decisions"]));
    expect(visibleIn(items, "DEV", false, ["project.view"]).map((i) => i.href)).not.toContain("/dev"); // no ai.context anywhere
    expect(visibleIn(items, "PL", false, null).map((i) => i.href)).toContain("/reports"); // still loading: workspace rule only
    expect(visibleIn(items, "MEMBER", true, []).map((i) => i.href)).toContain("/me/reports"); // ADMIN
    expect(menuPermissions({ ...base, permissions: ["project.view"], permissions_any: ["project.view", "ai.context"] })).toEqual(["project.view"]);
    expect(menuPermissions({ ...base, permissions_any: ["ai.context"] })).toEqual(["ai.context"]);
  });

  it("shows the admin screen to ADMIN only, in any workspace", () => {
    expect(shown("PM")).not.toContain("/admin");
    expect(shown("DEV", true)).toContain("/admin");
  });
});
