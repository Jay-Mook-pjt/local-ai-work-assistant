"use client";

import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { onLoginPage, useStoredValue, writeStored } from "@/components/layout/storage";
import { listProjects } from "@/services/projects";
import type { Project } from "@/types/project";

// The project the user is working on (DESIGN.md §9.1). Chosen in the sidebar's switcher, remembered in this browser,
// and set automatically on a project's own page. Screens read it with useCurrentProject() to narrow their lists.
const KEY = "lawa.project";
const ID = /^[0-9a-f]{32}$/;

type Ctx = {
  projects: Project[];
  loaded: boolean;
  current: Project | null;
  setCurrent: (id: string | null) => void;
  reload: () => void;
};

const ProjectCtx = createContext<Ctx>({ projects: [], loaded: false, current: null, setCurrent: () => undefined, reload: () => undefined });

export function ProjectProvider({ children }: { children: ReactNode }) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loaded, setLoaded] = useState(false);
  const raw = useStoredValue(KEY);
  const storedId = raw && ID.test(raw) ? raw : null;
  const [tick, setTick] = useState(0);

  // the visible projects may change while the app is open (leaving a project): reload them when the window comes back
  useEffect(() => {
    let last = Date.now();
    const again = () => {
      if (document.visibilityState === "visible" && Date.now() - last > 30_000) {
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

  useEffect(() => {
    if (onLoginPage()) return;
    let alive = true;
    listProjects()
      .then((ps) => alive && setProjects(ps))
      .catch(() => alive && setProjects([]))
      .finally(() => alive && setLoaded(true));
    return () => {
      alive = false;
    };
  }, [tick]);

  const setCurrent = useCallback((id: string | null) => writeStored(KEY, id), []);

  const currentId = storedId;

  const value = useMemo<Ctx>(() => {
    const current = projects.find((p) => p.id === currentId) ?? null;
    return { projects, loaded, current, setCurrent, reload: () => setTick((t) => t + 1) };
  }, [projects, loaded, currentId, setCurrent]);

  return <ProjectCtx.Provider value={value}>{children}</ProjectCtx.Provider>;
}

export function useCurrentProject(): Ctx {
  return useContext(ProjectCtx);
}

/** On a project's own page that project becomes the current one. Reads the URL, so it sits in its own Suspense
 *  boundary (request-time data on dynamic routes). */
export function ProjectRouteSync() {
  const pathname = usePathname();
  const raw = useStoredValue(KEY);
  const routeId = /^\/projects\/([0-9a-f]{32})/.exec(pathname ?? "")?.[1] ?? null;
  useEffect(() => {
    if (routeId && routeId !== raw) writeStored(KEY, routeId);
  }, [routeId, raw]);
  return null;
}
