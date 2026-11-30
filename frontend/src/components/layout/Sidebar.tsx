"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Icon, type IconName } from "@/components/common/Icon";
import { cx } from "@/components/common/ui";
import { getAccess } from "@/services/si";

type NavItem = { href: string; label: string; icon: IconName; match: (p: string) => boolean; sub?: boolean };

// Menu order follows the directive (Dashboard, AI Assistant, Projects, Meetings, Tasks, Decisions, Issues,
// Documents, Reports, Workflow, Settings); mail and the older history screen sit next to the items they extend.
const GROUPS: { title?: string; items: NavItem[] }[] = [
  {
    items: [
      { href: "/", label: "대시보드", icon: "dashboard", match: (p) => p === "/" },
      { href: "/portfolio", label: "프로젝트 포트폴리오", icon: "report", match: (p) => p.startsWith("/portfolio") },
      { href: "/assistant", label: "AI 어시스턴트", icon: "chat", match: (p) => p.startsWith("/assistant") },
    ],
  },
  {
    title: "프로젝트 업무",
    items: [
      { href: "/projects", label: "프로젝트", icon: "folder", match: (p) => p.startsWith("/projects") },
      { href: "/requirements", label: "요구사항", icon: "check", match: (p) => p.startsWith("/requirements"), sub: true },
      { href: "/change-requests", label: "변경 요청", icon: "refresh", match: (p) => p.startsWith("/change-requests"), sub: true },
      { href: "/deliverables", label: "산출물", icon: "file", match: (p) => p.startsWith("/deliverables"), sub: true },
      { href: "/quality", label: "테스트 · 품질", icon: "check", match: (p) => p.startsWith("/quality"), sub: true },
      { href: "/meetings", label: "회의록", icon: "meetings", match: (p) => p === "/meetings" || /^\/meetings\/(?!new)/.test(p) },
      { href: "/meetings/new", label: "새 회의록 생성", icon: "plus", match: (p) => p === "/meetings/new", sub: true },
      { href: "/tasks", label: "업무", icon: "tasks", match: (p) => p.startsWith("/tasks") },
      { href: "/decisions", label: "결정사항", icon: "check", match: (p) => p.startsWith("/decisions") },
      { href: "/issues", label: "이슈", icon: "alert", match: (p) => p.startsWith("/issues") },
      { href: "/documents", label: "문서", icon: "file", match: (p) => p.startsWith("/documents") },
    ],
  },
  {
    title: "보고 · 공유",
    items: [
      { href: "/reports", label: "보고서", icon: "report", match: (p) => p.startsWith("/reports") },
      { href: "/workflow", label: "워크플로", icon: "refresh", match: (p) => p.startsWith("/workflow") },
      { href: "/emails", label: "메일", icon: "mail", match: (p) => p.startsWith("/emails") },
    ],
  },
  {
    title: "기타",
    items: [
      { href: "/history", label: "이력", icon: "history", match: (p) => p.startsWith("/history") },
      { href: "/settings", label: "설정", icon: "settings", match: (p) => p.startsWith("/settings") },
    ],
  },
];
// SI-K: shown to system administrators only (the page and its API check it again)
const ADMIN_ITEM: NavItem = { href: "/admin", label: "관리", icon: "settings", match: (p) => p.startsWith("/admin") };

function useIsAdmin(): boolean {
  const [admin, setAdmin] = useState(false);
  useEffect(() => {
    let alive = true;
    getAccess()
      .then((a) => alive && setAdmin(a.system_role === "ADMIN"))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);
  return admin;
}

type Props = { onNavigate?: () => void };

// usePathname() is request-time data on dynamic routes (e.g. /meetings/[id]),
// so the highlighted nav streams in behind a Suspense boundary.
export function Sidebar(props: Props) {
  return (
    <Suspense fallback={<SidebarView pathname="" {...props} />}>
      <SidebarWithPath {...props} />
    </Suspense>
  );
}

function SidebarWithPath(props: Props) {
  return <SidebarView pathname={usePathname()} {...props} />;
}

function SidebarView({ pathname, onNavigate }: Props & { pathname: string }) {
  const admin = useIsAdmin();
  const groups = admin ? GROUPS.map((g, i) => (i === GROUPS.length - 1 ? { ...g, items: [...g.items, ADMIN_ITEM] } : g)) : GROUPS;
  return (
    <nav className="flex h-full flex-col">
      <div className="flex h-16 items-center gap-2.5 px-5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
          <Icon name="audio" className="h-4 w-4" />
        </div>
        <div className="leading-tight">
          <p className="text-sm font-semibold">AI Work Assistant</p>
          <p className="muted text-xs">Local Meeting Agent</p>
        </div>
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-2">
        {groups.map((g, gi) => (
          <div key={gi} className={gi ? "mt-3" : undefined}>
            {g.title && <p className="muted px-3 pb-1 text-[11px] font-semibold tracking-wide">{g.title}</p>}
            <ul className="space-y-0.5">
              {g.items.map((item) => {
                const active = item.match(pathname);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={cx(
                        "flex items-center gap-3 rounded-lg px-3 font-medium transition-colors",
                        item.sub ? "py-1.5 pl-9 text-[13px]" : "py-2 text-sm",
                        active
                          ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300"
                          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100",
                      )}
                    >
                      <Icon name={item.icon} className={item.sub ? "h-4 w-4" : "h-[18px] w-[18px]"} />
                      {item.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>
      <p className="muted px-5 py-4 text-xs">모든 처리는 이 Mac 안에서만 수행됩니다.</p>
    </nav>
  );
}
