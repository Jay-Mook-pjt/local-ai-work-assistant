"use client";

import { Bell, Check, ChevronRight, LogOut, Menu, Monitor, Moon, Search, Settings, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { applyTheme, useThemePref, type ThemePref } from "@/components/layout/ThemeToggle";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { onLoginPage } from "@/components/layout/storage";
import { useWorkspace } from "@/components/layout/WorkspaceContext";
import { ALL_NAV, PROJECT_TAB_LABEL, SEGMENT_LABEL, WORK_KIND_SEGMENT } from "@/components/layout/nav";
import { approvalHref, approvalLabel, loadNotifications, pendingApprovals, type NotificationDetail } from "@/components/layout/notifications";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  IconButton,
  Kbd,
  Spinner,
  cn,
} from "@/components/ui";
import { JOB_STATUS_LABEL } from "@/lib/format";
import { WORKSPACE_LABEL } from "@/lib/workspace";
import { api } from "@/services/api";
import type { JobStatus } from "@/types/meeting";

// DESIGN.md §9.1 Topbar (48px, opaque): breadcrumbs · search (⌘K) · notifications · AI engine · theme · user.

// ---- breadcrumbs ------------------------------------------------------------------------------------------------
function useCrumbs(): { label: string; href?: string }[] {
  const pathname = usePathname() ?? "/";
  const params = useSearchParams();
  const { projects } = useCurrentProject();
  if (pathname === "/") return [{ label: "대시보드" }];
  const parts = pathname.split("/").filter(Boolean);
  const crumbs: { label: string; href?: string }[] = [];
  let path = "";
  parts.forEach((seg, i) => {
    path += `/${seg}`;
    const last = i === parts.length - 1;
    const nav = ALL_NAV.find((n) => n.href === path);
    // role-based workspace PHASE 5: /me/tasks/{kind}/{id} — the kind is a label only (no page of its own)
    const workKind = parts[0] === "me" && parts[1] === "tasks" && i === 2 ? WORK_KIND_SEGMENT[seg]
      : parts[0] === "quality" && seg === "runs" && i === 1 ? "테스트 수행" : undefined; // PHASE 7: /quality/runs/{id} — no page of its own
    let label = workKind ?? nav?.label ?? SEGMENT_LABEL[seg];
    if (!label && /^[0-9a-f]{32}$/.test(seg)) {
      label = parts[0] === "projects" ? (projects.find((p) => p.id === seg)?.name ?? "프로젝트") : "상세";
    }
    crumbs.push({ label: label ?? seg, href: last || workKind ? undefined : path });
  });
  const tab = parts[0] === "projects" && parts.length === 2 ? params.get("tab") : null;
  if (tab && PROJECT_TAB_LABEL[tab]) {
    crumbs[crumbs.length - 1].href = path;
    crumbs.push({ label: PROJECT_TAB_LABEL[tab] });
  }
  return crumbs;
}

function Breadcrumbs() {
  const crumbs = useCrumbs();
  return (
    <nav aria-label="현재 위치" className="min-w-0">
      <ol className="flex min-w-0 items-center gap-1 text-small">
        {crumbs.map((c, i) => {
          const last = i === crumbs.length - 1;
          return (
            <li key={i} className={cn("flex min-w-0 items-center gap-1", !last && "max-md:hidden")}>
              {i > 0 && <ChevronRight aria-hidden className="size-3.5 shrink-0 text-muted-foreground max-md:hidden" />}
              {c.href && !last ? (
                <Link href={c.href} className="truncate text-muted-foreground hover:text-foreground">
                  {c.label}
                </Link>
              ) : (
                <span aria-current={last ? "page" : undefined} className="truncate font-medium text-foreground">
                  {c.label}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

// ---- notifications --------------------------------------------------------------------------------------------
function NotificationMenu() {
  const [count, setCount] = useState(0);
  const [detail, setDetail] = useState<NotificationDetail | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (onLoginPage()) return;
    let alive = true;
    const tick = () => pendingApprovals().then((a) => alive && setCount(a.length), () => undefined);
    void tick();
    const t = setInterval(tick, 60_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  const open = () => {
    setLoading(true);
    loadNotifications()
      .then((d) => {
        setDetail(d);
        setCount(d.approvals.length);
      })
      .finally(() => setLoading(false));
  };
  const total = detail ? detail.approvals.length + detail.steps.length + (detail.overdue ? 1 : 0) + detail.running.length : count;

  return (
    <DropdownMenu onOpenChange={(o) => o && open()}>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={`알림${count ? ` ${count}건` : ""}`} className="relative grid size-8 place-items-center rounded-sm text-foreground-secondary hover:bg-surface-muted hover:text-foreground">
          <Bell className="size-4" strokeWidth={1.75} />
          {count > 0 && (
            <span className="tabular absolute top-1 right-0.5 min-w-4 rounded-full bg-danger px-1 text-caption leading-4 font-semibold text-danger-foreground">{count > 99 ? "99+" : count}</span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-80 p-0">
        <div className="flex items-center justify-between border-b border-border px-3 py-2">
          <p className="text-body font-semibold">알림</p>
          {loading && <Spinner className="size-3.5 text-muted-foreground" />}
        </div>
        <div className="max-h-[60vh] overflow-y-auto p-1">
          {detail && total === 0 && <p className="px-2 py-6 text-center text-small text-muted-foreground">확인할 항목이 없습니다.</p>}
          {detail && detail.approvals.length > 0 && (
            <>
              <DropdownMenuLabel>승인 대기 {detail.approvals.length}건</DropdownMenuLabel>
              {detail.approvals.slice(0, 8).map((a) => (
                <DropdownMenuItem key={a.id} asChild>
                  <Link href={approvalHref(a)} className="h-auto items-start py-1.5">
                    <span className="mt-0.5 size-1.5 shrink-0 rounded-full bg-warning" aria-hidden />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-body">{a.title}</span>
                      <span className="block text-caption text-muted-foreground">{approvalLabel(a.kind)}</span>
                    </span>
                  </Link>
                </DropdownMenuItem>
              ))}
            </>
          )}
          {detail && detail.steps.length > 0 && (
            <>
              <DropdownMenuLabel>워크플로 확인 대기 {detail.steps.length}건</DropdownMenuLabel>
              {detail.steps.slice(0, 5).map((s) => (
                <DropdownMenuItem key={`${s.execution_id}-${s.step.name}`} asChild>
                  <Link href="/workflow" className="h-auto py-1.5">
                    <span className="min-w-0 flex-1 truncate">
                      {s.workflow_label}
                      {s.target_title ? ` · ${s.target_title}` : ""}
                    </span>
                  </Link>
                </DropdownMenuItem>
              ))}
            </>
          )}
          {detail && detail.overdue > 0 && (
            <>
              <DropdownMenuLabel>업무</DropdownMenuLabel>
              <DropdownMenuItem asChild>
                <Link href="/tasks?overdue=1">
                  <span className="size-1.5 shrink-0 rounded-full bg-danger" aria-hidden />
                  마감이 지난 업무 {detail.overdue}건
                </Link>
              </DropdownMenuItem>
            </>
          )}
          {detail && detail.running.length > 0 && (
            <>
              <DropdownMenuLabel>AI 처리 중</DropdownMenuLabel>
              {detail.running.map((j) => (
                <DropdownMenuItem key={j.id} asChild>
                  <Link href={`/meetings/${j.meetingId}`}>
                    <Spinner className="size-3.5 text-info" />
                    <span className="min-w-0 flex-1 truncate">{j.title}</span>
                    <span className="text-caption text-muted-foreground">{JOB_STATUS_LABEL[j.status as JobStatus] ?? j.status}</span>
                  </Link>
                </DropdownMenuItem>
              ))}
            </>
          )}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// ---- AI engine status -----------------------------------------------------------------------------------------
function EngineStatus() {
  const [state, setState] = useState<"checking" | "ok" | "degraded" | "down">("checking");
  const [detail, setDetail] = useState("");
  useEffect(() => {
    if (onLoginPage()) return;
    let alive = true;
    const check = () =>
      api
        .health()
        .then((h) => {
          if (!alive) return;
          setState(h.status === "ok" ? "ok" : "degraded");
          const bad = Object.entries(h.components ?? {})
            .filter(([, c]) => !c.ok)
            .map(([k]) => k);
          setDetail(bad.length ? `오류: ${bad.join(", ")}` : `LLM ${h.llm_model}`);
        })
        .catch(() => alive && setState("down"));
    void check();
    const t = setInterval(check, 30_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  const meta = {
    checking: ["bg-neutral", "확인 중"],
    ok: ["bg-success", "AI 엔진 정상"],
    degraded: ["bg-warning", "일부 구성요소 오류"],
    down: ["bg-danger", "백엔드 연결 안 됨"],
  }[state];
  return (
    <Link
      href="/settings"
      title={`${meta[1]}${detail ? ` · ${detail}` : ""} — 설정에서 상세 보기`}
      className="flex h-8 items-center gap-1.5 rounded-sm px-2 text-caption font-medium whitespace-nowrap text-foreground-secondary hover:bg-surface-muted"
    >
      <span aria-hidden className={cn("size-2 rounded-full", meta[0])} />
      <span className="max-lg:sr-only">{meta[1]}</span>
    </Link>
  );
}

// ---- theme ----------------------------------------------------------------------------------------------------
const THEMES: { id: ThemePref; label: string; icon: typeof Sun }[] = [
  { id: "light", label: "라이트", icon: Sun },
  { id: "dark", label: "다크", icon: Moon },
  { id: "system", label: "시스템 설정", icon: Monitor },
];

function ThemeMenu() {
  const pref = useThemePref();
  const Current = THEMES.find((t) => t.id === pref)?.icon ?? Monitor;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <IconButton label={`테마: ${THEMES.find((t) => t.id === pref)?.label}`}>
          <Current />
        </IconButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-40">
        <DropdownMenuLabel>테마</DropdownMenuLabel>
        {THEMES.map((t) => (
          <DropdownMenuItem key={t.id} onSelect={() => applyTheme(t.id)} className={cn(pref === t.id && "text-primary")}>
            <t.icon />
            {t.label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// ---- user -----------------------------------------------------------------------------------------------------
function UserMenu() {
  const { access, workspace, overridden, available, setViewAs } = useWorkspace();
  const [fallback, setFallback] = useState<string | null>(null);
  useEffect(() => {
    if (onLoginPage() || access) return;
    const t = setTimeout(() => api.authStatus().then((s) => s.username && setFallback(s.username), () => undefined), 3000);
    return () => clearTimeout(t);
  }, [access]);
  const me = access ? { name: access.display_name || access.username, role: access.role_label } : fallback ? { name: fallback, role: "" } : null;
  if (!me) return null;
  const initials = me.name.replace(/\s/g, "").slice(0, 2).toUpperCase();
  const logout = async () => {
    await api.logout().catch(() => undefined);
    // Full navigation: drop every screen state of the ended session.
    window.location.replace("/login");
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label={`사용자 메뉴: ${me.name}`} className="grid size-8 place-items-center rounded-full border border-border bg-surface-muted text-caption font-semibold text-foreground-secondary hover:border-border-strong">
          {initials}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-56">
        <div className="px-2 py-1.5">
          <p className="truncate text-body font-medium">{me.name}</p>
          {me.role && <p className="text-caption text-muted-foreground">{me.role}</p>}
        </div>
        {available.length > 1 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>업무 공간 보기</DropdownMenuLabel>
            {available.map((w) => (
              <DropdownMenuItem key={w} onSelect={() => setViewAs(w)}>
                <span className="flex-1">{WORKSPACE_LABEL[w]}</span>
                {w === workspace && <Check className="text-primary" />}
              </DropdownMenuItem>
            ))}
            {overridden && <DropdownMenuItem onSelect={() => setViewAs(null)}>내 역할 기준으로 되돌리기</DropdownMenuItem>}
          </>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/settings">
            <Settings />
            설정
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void logout()}>
          <LogOut />
          로그아웃
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function Topbar({ onOpenMenu, onOpenSearch }: { onOpenMenu: () => void; onOpenSearch: () => void }) {
  return (
    <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b border-border bg-surface px-3 sm:px-6">
      <IconButton label="메뉴 열기" className="lg:hidden" onClick={onOpenMenu}>
        <Menu />
      </IconButton>
      <Suspense fallback={<span className="flex-1" />}>
        <div className="min-w-0 flex-1 md:flex-none md:basis-1/3">
          <Breadcrumbs />
        </div>
      </Suspense>
      <div className="flex min-w-0 flex-1 justify-end md:justify-center">
        <button
          type="button"
          onClick={onOpenSearch}
          aria-label="검색 및 명령 (⌘K)"
          className="flex h-8 items-center gap-2 rounded-sm border border-border bg-background text-small text-muted-foreground hover:border-border-strong max-md:size-8 max-md:justify-center md:w-full md:max-w-sm md:px-2.5"
        >
          <Search className="size-4 shrink-0" />
          <span className="flex-1 truncate text-left max-md:hidden">화면, 프로젝트, 회의 검색…</span>
          <Kbd className="max-md:hidden">⌘K</Kbd>
        </button>
      </div>
      <div className="flex shrink-0 items-center gap-0.5 md:basis-1/3 md:justify-end">
        <NotificationMenu />
        <EngineStatus />
        <ThemeMenu />
        <UserMenu />
      </div>
    </header>
  );
}

