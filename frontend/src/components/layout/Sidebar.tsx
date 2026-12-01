"use client";

import { Check, ChevronsUpDown, FolderKanban, LayoutGrid, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Suspense } from "react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger, Tooltip, cn } from "@/components/ui";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { NAV_FOOTER, NAV_GROUPS, type NavItem } from "@/components/layout/nav";
import { useWorkspace } from "@/components/layout/WorkspaceContext";
import { WORKSPACE_LABEL, visibleIn } from "@/lib/workspace";

// DESIGN.md §9.1–9.2: product mark · project switcher · grouped menu (no indented sub-items) · footer (history,
// settings, admin, collapse). 240px, or 56px icons-only when collapsed (remembered by AppShell).

type Props = { collapsed?: boolean; onToggleCollapse?: () => void; onNavigate?: () => void };

// usePathname() is request-time data on dynamic routes, so the highlighted menu streams in behind Suspense.
export function Sidebar(props: Props) {
  return (
    <Suspense fallback={<SidebarView pathname="" {...props} />}>
      <SidebarWithPath {...props} />
    </Suspense>
  );
}

function SidebarWithPath(props: Props) {
  return <SidebarView pathname={usePathname() ?? ""} {...props} />;
}

function ProjectSwitcher({ collapsed, onNavigate }: { collapsed?: boolean; onNavigate?: () => void }) {
  const { projects, current, setCurrent } = useCurrentProject();
  const router = useRouter();
  const go = (id: string | null) => {
    setCurrent(id);
    onNavigate?.();
    router.push(id ? `/projects/${id}` : "/portfolio");
  };
  const trigger = (
    <button
      type="button"
      aria-label={`프로젝트 선택: ${current ? current.name : "전체 프로젝트"}`}
      className={cn(
        "flex h-8 w-full items-center gap-2 rounded-sm border border-border-strong bg-surface text-left text-small hover:bg-surface-muted",
        collapsed ? "justify-center px-0" : "px-2",
      )}
    >
      {current ? <FolderKanban className="size-4 shrink-0 text-muted-foreground" /> : <LayoutGrid className="size-4 shrink-0 text-muted-foreground" />}
      {!collapsed && (
        <>
          <span className="min-w-0 flex-1 truncate font-medium">{current ? current.name : "전체 프로젝트"}</span>
          {current && <span className="shrink-0 rounded-xs border border-border px-1 font-mono text-caption text-muted-foreground">{current.project_code}</span>}
          <ChevronsUpDown className="size-3.5 shrink-0 text-muted-foreground" />
        </>
      )}
    </button>
  );
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-[60vh] w-64 overflow-y-auto">
        <DropdownMenuItem onSelect={() => go(null)}>
          <LayoutGrid />
          <span className="flex-1">전체 프로젝트</span>
          {!current && <Check className="text-primary" />}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>프로젝트 {projects.length}개</DropdownMenuLabel>
        {projects.map((p) => (
          <DropdownMenuItem key={p.id} onSelect={() => go(p.id)}>
            <FolderKanban />
            <span className="min-w-0 flex-1 truncate">{p.name}</span>
            <span className="font-mono text-caption text-muted-foreground">{p.project_code}</span>
            {current?.id === p.id && <Check className="text-primary" />}
          </DropdownMenuItem>
        ))}
        {!projects.length && <p className="px-2 py-1.5 text-small text-muted-foreground">볼 수 있는 프로젝트가 없습니다.</p>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function NavLink({ item, active, collapsed, href, onNavigate }: { item: NavItem; active: boolean; collapsed?: boolean; href: string; onNavigate?: () => void }) {
  const Icon = item.icon;
  const link = (
    <Link
      href={href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      aria-label={collapsed ? item.label : undefined}
      className={cn(
        "relative flex h-8 items-center gap-2.5 rounded-sm text-body font-medium transition-colors",
        collapsed ? "justify-center px-0" : "px-2",
        active ? "bg-primary-subtle text-primary" : "text-foreground-secondary hover:bg-surface-muted hover:text-foreground",
      )}
    >
      <Icon className="size-[18px] shrink-0" strokeWidth={1.75} aria-hidden />
      {!collapsed && <span className="truncate">{item.label}</span>}
    </Link>
  );
  return collapsed ? (
    <Tooltip content={item.label} side="right">
      {link}
    </Tooltip>
  ) : (
    link
  );
}

function SidebarView({ pathname, collapsed, onToggleCollapse, onNavigate }: Props & { pathname: string }) {
  const { isAdmin, workspace, overridden, setViewAs, perms } = useWorkspace();
  const { current } = useCurrentProject();
  const groups = NAV_GROUPS.map((g) => ({ ...g, items: visibleIn(g.items, workspace, isAdmin, perms) })).filter((g) => g.items.length);
  const href = (item: NavItem) => (item.projectParam && current ? `${item.href}?project=${current.id}` : item.href);
  return (
    <nav aria-label="주 메뉴" className="flex h-full flex-col">
      <div className={cn("flex h-12 shrink-0 items-center gap-2", collapsed ? "justify-center" : "px-4")}>
        <span aria-hidden className="grid size-6 shrink-0 place-items-center rounded-sm bg-primary text-caption font-semibold text-primary-foreground">
          SI
        </span>
        {!collapsed && <span className="truncate text-body font-semibold">SI Intelligence</span>}
      </div>
      <div className={cn("shrink-0 pb-2", collapsed ? "px-2" : "px-3")}>
        <ProjectSwitcher collapsed={collapsed} onNavigate={onNavigate} />
        {!collapsed && (
          <p className="mt-1.5 flex items-center gap-1.5 px-1 text-caption text-muted-foreground">
            <span className="truncate">{WORKSPACE_LABEL[workspace]} 업무 공간</span>
            {overridden && (
              <button type="button" onClick={() => setViewAs(null)} className="shrink-0 text-primary hover:underline" title="내 역할 기준 보기로 돌아가기">
                보기 전환됨 · 되돌리기
              </button>
            )}
          </p>
        )}
      </div>
      <div className={cn("min-h-0 flex-1 overflow-y-auto pb-3", collapsed ? "px-2" : "px-3")}>
        {groups.map((g, gi) => (
          <div key={gi} className={gi ? "mt-4" : "mt-1"}>
            {g.title &&
              (collapsed ? (
                <div aria-hidden className="mx-2 mb-2 h-px bg-border" />
              ) : (
                <p className="mb-1 px-2 text-caption font-medium text-muted-foreground">{g.title}</p>
              ))}
            <ul className="space-y-0.5">
              {g.items.map((item) => (
                <li key={item.href}>
                  <NavLink item={item} href={href(item)} active={item.match(pathname)} collapsed={collapsed} onNavigate={onNavigate} />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className={cn("shrink-0 space-y-0.5 border-t border-border py-2", collapsed ? "px-2" : "px-3")}>
        {visibleIn(NAV_FOOTER, workspace, isAdmin, perms).map((item) => (
          <NavLink key={item.href} item={item} href={item.href} active={item.match(pathname)} collapsed={collapsed} onNavigate={onNavigate} />
        ))}
        {onToggleCollapse && (
          <button
            type="button"
            onClick={onToggleCollapse}
            aria-label={collapsed ? "사이드바 펼치기" : "사이드바 접기"}
            title={collapsed ? "사이드바 펼치기 (⌘\\)" : "사이드바 접기 (⌘\\)"}
            className={cn(
              "flex h-8 w-full items-center gap-2.5 rounded-sm text-body font-medium text-muted-foreground hover:bg-surface-muted hover:text-foreground",
              collapsed ? "justify-center" : "px-2",
            )}
          >
            {collapsed ? <PanelLeftOpen className="size-[18px]" strokeWidth={1.75} /> : <PanelLeftClose className="size-[18px]" strokeWidth={1.75} />}
            {!collapsed && "사이드바 접기"}
          </button>
        )}
      </div>
    </nav>
  );
}
