import type { Access, Workspace } from "@/types/si";

// Role-based workspace (docs/role-workspace/PHASE0-analysis.md §6). One app: the workspace only decides which
// menus and panels come first. Permissions are always checked by the backend, whatever the workspace.

export const WORKSPACES: Workspace[] = ["PM", "PL", "DEV", "QA", "MEMBER"];
export const WORKSPACE_LABEL: Record<Workspace, string> = { PM: "PM", PL: "PL", DEV: "개발자", QA: "테스트", MEMBER: "구성원" };

const isWorkspace = (v: unknown): v is Workspace => typeof v === "string" && (WORKSPACES as string[]).includes(v);

/** Workspaces the user may switch the view to: the ones of their own project roles (ADMIN: all). */
export function availableWorkspaces(access: Access | null | undefined): Workspace[] {
  if (!access) return [];
  if (access.system_role === "ADMIN") return [...WORKSPACES];
  const own = new Set<Workspace>([...(access.projects ?? []).map((p) => p.workspace), ...(access.workspace ? [access.workspace] : [])]);
  return WORKSPACES.filter((w) => own.has(w));
}

/** The workspace in effect: a valid "view as" choice, else the role in the current project, else the default one. */
export function resolveWorkspace(access: Access | null | undefined, viewAs: string | null): { workspace: Workspace; overridden: boolean } {
  const natural: Workspace = access?.project_workspace ?? access?.workspace ?? "MEMBER";
  if (isWorkspace(viewAs) && viewAs !== natural && availableWorkspaces(access).includes(viewAs)) return { workspace: viewAs, overridden: true };
  return { workspace: natural, overridden: false };
}

/** Menu entries shown in a workspace: items without `workspaces` are for everyone; admin-only items need ADMIN. */
export function visibleIn<T extends { workspaces?: Workspace[]; adminOnly?: boolean }>(items: T[], workspace: Workspace, isAdmin: boolean): T[] {
  return items.filter((i) => (!i.adminOnly || isAdmin) && (!i.workspaces || i.workspaces.includes(workspace)));
}
