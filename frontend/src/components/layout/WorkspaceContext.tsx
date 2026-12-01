"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { onLoginPage, useStoredValue, writeStored } from "@/components/layout/storage";
import { WORKSPACES, availableWorkspaces, menuPermissions, resolveWorkspace } from "@/lib/workspace";
import { getAccess } from "@/services/si";
import type { Access, Permission, Workspace } from "@/types/si";

// Role-based workspace PHASE 2: who the user is (GET /api/me/access, once per current project) and which workspace the
// shell shows. "View as" (lawa.workspace) only changes the layout; the backend checks permissions on every call.
const VIEW_KEY = "lawa.workspace";
// the last workspace shown, so the menu does not change shape while /api/me/access is loading after a reload
const LAST_KEY = "lawa.workspace.last";

type Ctx = {
  access: Access | null;
  isAdmin: boolean;
  workspace: Workspace;
  /** true when "view as" differs from the user's role here */
  overridden: boolean;
  available: Workspace[];
  /** permissions the menu follows (server answer; null while loading) */
  perms: Permission[] | null;
  setViewAs: (w: Workspace | null) => void;
};

const WorkspaceCtx = createContext<Ctx>({ access: null, isAdmin: false, workspace: "MEMBER", overridden: false, available: [], perms: null, setViewAs: () => undefined });
// permissions may change while the app is open (a role change, leaving a project): ask again when the window comes back
const REFRESH_AFTER_MS = 30_000;

const isWorkspace = (v: string | null): v is Workspace => !!v && (WORKSPACES as string[]).includes(v);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { current } = useCurrentProject();
  const projectId = current?.id ?? null;
  const [access, setAccess] = useState<Access | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let last = Date.now();
    const again = () => {
      if (document.visibilityState === "visible" && Date.now() - last > REFRESH_AFTER_MS) {
        last = Date.now();
        setTick((t) => t + 1);
      }
    };
    document.addEventListener("visibilitychange", again);
    window.addEventListener("focus", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      window.removeEventListener("focus", again);
    };
  }, []);
  const viewAs = useStoredValue(VIEW_KEY);
  const last = useStoredValue(LAST_KEY);

  useEffect(() => {
    if (onLoginPage()) return;
    let alive = true;
    // a remembered project the user can no longer see answers 404 → fall back to the user-level answer
    getAccess(projectId ?? undefined)
      .catch(() => (projectId ? getAccess() : Promise.reject(new Error("no access"))))
      .then((a) => alive && setAccess(a))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [projectId, tick]);

  const setViewAs = useCallback((w: Workspace | null) => writeStored(VIEW_KEY, w), []);

  const resolved = access ? resolveWorkspace(access, viewAs) : null;
  useEffect(() => {
    if (resolved && resolved.workspace !== last) writeStored(LAST_KEY, resolved.workspace);
  }, [resolved?.workspace, last]); // eslint-disable-line react-hooks/exhaustive-deps -- only the resolved name matters

  const value = useMemo<Ctx>(() => {
    const r = access ? resolveWorkspace(access, viewAs) : { workspace: (isWorkspace(last) ? last : "MEMBER") as Workspace, overridden: false };
    return {
      access,
      isAdmin: access?.system_role === "ADMIN",
      workspace: r.workspace,
      overridden: r.overridden,
      available: availableWorkspaces(access),
      perms: menuPermissions(access),
      setViewAs,
    };
  }, [access, viewAs, last, setViewAs]);

  return <WorkspaceCtx.Provider value={value}>{children}</WorkspaceCtx.Provider>;
}

export function useWorkspace(): Ctx {
  return useContext(WorkspaceCtx);
}
