"use client";

import {
  Suspense,
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { CommandPalette } from "@/components/layout/CommandPalette";
import {
  ProjectProvider,
  ProjectRouteSync,
} from "@/components/layout/ProjectContext";
import { Sidebar } from "@/components/layout/Sidebar";
import { WorkspaceProvider } from "@/components/layout/WorkspaceContext";
import { Topbar } from "@/components/layout/Topbar";
import {
  onLoginPage,
  useStoredValue,
  writeStored,
} from "@/components/layout/storage";
import { cn, useModal } from "@/components/ui";

// DESIGN.md §9.1 application shell: collapsible sidebar (240 / 56, remembered), opaque 48px topbar, command palette.
// Below 1024px the sidebar is an overlay opened from the topbar's menu button.
const COLLAPSE_KEY = "lawa.sidebar";

export function AppShell({ children }: { children: ReactNode }) {
  const collapsed = useStoredValue(COLLAPSE_KEY) === "1";
  // the mobile drawer closes when a menu item is chosen (Sidebar onNavigate)
  const [drawer, setDrawer] = useState(false);
  const drawerRef = useModal(drawer);
  const [palette, setPalette] = useState(false);

  const toggleCollapse = useCallback(
    () => writeStored(COLLAPSE_KEY, collapsed ? "0" : "1"),
    [collapsed],
  );

  // <html data-sidebar> drives the widths below; THEME_INIT_SCRIPT sets it before first paint (no expand → collapse
  // jump on reload), this keeps it in step afterwards.
  useEffect(() => {
    if (collapsed) document.documentElement.dataset.sidebar = "collapsed";
    else delete document.documentElement.dataset.sidebar;
  }, [collapsed]);

  useEffect(() => {
    if (onLoginPage()) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      } else if ((e.metaKey || e.ctrlKey) && e.key === "\\") {
        e.preventDefault();
        toggleCollapse();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggleCollapse]);

  return (
    <ProjectProvider>
      <WorkspaceProvider>
        <Suspense fallback={null}>
          <ProjectRouteSync />
        </Suspense>
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-surface focus:px-3 focus:py-2 focus:shadow-elevation-1"
        >
          본문으로 건너뛰기
        </a>
        <div className="flex min-h-screen">
          <aside
            className={cn(
              "fixed inset-y-0 left-0 z-20 hidden w-60 overflow-hidden border-r border-border bg-surface transition-[width] duration-150 ease-out in-data-[sidebar=collapsed]:w-14 lg:block",
            )}
          >
            <Sidebar collapsed={collapsed} onToggleCollapse={toggleCollapse} />
          </aside>

          {/* below 1024px: the menu as a native modal dialog (focus trap, Esc, backdrop click closes) */}
          <dialog
            ref={drawerRef}
            aria-label="메뉴"
            onCancel={(e) => {
              e.preventDefault();
              setDrawer(false);
            }}
            onClick={(e) => e.target === e.currentTarget && setDrawer(false)}
            className="m-0 h-dvh max-h-dvh w-72 max-w-[85vw] border-r border-border bg-surface p-0 text-foreground shadow-elevation-2 backdrop:bg-overlay lg:hidden"
          >
            {drawer && <Sidebar onNavigate={() => setDrawer(false)} />}
          </dialog>

          <div className="flex min-w-0 flex-1 flex-col transition-[padding] duration-150 ease-out lg:pl-60 in-data-[sidebar=collapsed]:lg:pl-14">
            <Topbar
              onOpenMenu={() => setDrawer(true)}
              onOpenSearch={() => setPalette(true)}
            />
            <main id="main" className="w-full min-w-0 flex-1 px-4 py-6 sm:px-6">
              <div className="mx-auto w-full max-w-[1600px]">{children}</div>
            </main>
          </div>
        </div>
        <CommandPalette open={palette} onClose={() => setPalette(false)} />
      </WorkspaceProvider>
    </ProjectProvider>
  );
}
