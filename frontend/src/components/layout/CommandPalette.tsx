"use client";

import { Command } from "cmdk";
import { CalendarClock, CornerDownLeft, FolderKanban, LayoutGrid, Monitor, Moon, Plus, Search, Sun } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { applyTheme } from "@/components/layout/ThemeToggle";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { useWorkspace } from "@/components/layout/WorkspaceContext";
import { ALL_NAV } from "@/components/layout/nav";
import { Kbd, cn } from "@/components/ui";
import { listMeetings } from "@/services/meetings";
import type { Meeting } from "@/types/meeting";

// DESIGN.md §9.1 Command palette (⌘K / Ctrl+K): go to a screen, switch project, start a meeting, recent meetings,
// theme. Search uses data the app already loads; nothing new is sent anywhere.
export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  // every screen the user may open is here, also the ones the current workspace leaves out of the sidebar (decision D4)
  const { isAdmin } = useWorkspace();
  const ref = useRef<HTMLDialogElement>(null);
  const { projects, setCurrent } = useCurrentProject();
  const [query, setQuery] = useState("");
  const [meetings, setMeetings] = useState<Meeting[] | null>(null);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) {
      d.showModal();
      // showModal focuses the first focusable element; the search box is the one to type into
      d.querySelector<HTMLInputElement>("[cmdk-input]")?.focus();
    }
    if (!open && d.open) d.close();
    return () => {
      if (d.open) d.close();
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    if (meetings === null)
      listMeetings()
        .then((ms) => setMeetings([...ms].sort((a, b) => (b.meeting_date ?? "").localeCompare(a.meeting_date ?? "")).slice(0, 30)))
        .catch(() => setMeetings([]));
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps -- load recent meetings once per page view

  const close = () => {
    setQuery("");
    onClose();
  };
  const run = (fn: () => void) => {
    close();
    fn();
  };

  return (
    <dialog
      ref={ref}
      aria-label="검색 및 명령"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      onClick={(e) => e.target === e.currentTarget && close()}
      className="mx-auto mt-[12vh] w-[min(94vw,600px)] overflow-hidden rounded-md border border-border bg-surface-raised p-0 text-foreground shadow-elevation-2 backdrop:bg-overlay"
    >
      {open && (
        <Command label="검색 및 명령" loop className="flex max-h-[min(70vh,560px)] flex-col">
          <div className="flex items-center gap-2 border-b border-border px-3">
            <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <Command.Input
              value={query}
              onValueChange={setQuery}
              placeholder="화면, 프로젝트, 회의 이름으로 찾기…"
              className="h-11 flex-1 bg-transparent text-body outline-none placeholder:text-muted-foreground"
            />
            <Kbd>Esc</Kbd>
          </div>
          <Command.List className="min-h-0 flex-1 overflow-y-auto p-1.5">
            <Command.Empty className="px-3 py-8 text-center text-small text-muted-foreground">‘{query}’과(와) 맞는 항목이 없습니다.</Command.Empty>

            <Group heading="동작">
              <Item icon={<Plus />} value="새 회의록 만들기 녹음 업로드" onSelect={() => run(() => router.push("/meetings/new"))}>
                새 회의록 만들기
              </Item>
            </Group>

            <Group heading="화면">
              {ALL_NAV.filter((n) => !n.adminOnly || isAdmin).map((n) => (
                <Item key={n.href} icon={<n.icon />} value={`${n.label} ${n.keywords ?? ""} ${n.href}`} onSelect={() => run(() => router.push(n.href))}>
                  {n.label}
                </Item>
              ))}
            </Group>

            <Group heading="프로젝트">
              <Item icon={<LayoutGrid />} value="전체 프로젝트 포트폴리오 all" onSelect={() => run(() => (setCurrent(null), router.push("/portfolio")))}>
                전체 프로젝트
              </Item>
              {projects.map((p) => (
                <Item
                  key={p.id}
                  icon={<FolderKanban />}
                  value={`${p.name} ${p.project_code} ${p.customer_name ?? ""} project-${p.id}`}
                  hint={p.project_code}
                  onSelect={() => run(() => (setCurrent(p.id), router.push(`/projects/${p.id}`)))}
                >
                  {p.name}
                </Item>
              ))}
            </Group>

            {!!meetings?.length && (
              <Group heading="최근 회의">
                {meetings.map((m) => (
                  <Item key={m.id} icon={<CalendarClock />} value={`${m.title} ${m.meeting_date ?? ""} meeting-${m.id}`} hint={m.meeting_date?.replaceAll("-", ".")} onSelect={() => run(() => router.push(`/meetings/${m.id}`))}>
                    {m.title}
                  </Item>
                ))}
              </Group>
            )}

            <Group heading="테마">
              <Item icon={<Sun />} value="라이트 테마 light" onSelect={() => run(() => applyTheme("light"))}>
                라이트 테마
              </Item>
              <Item icon={<Moon />} value="다크 테마 dark" onSelect={() => run(() => applyTheme("dark"))}>
                다크 테마
              </Item>
              <Item icon={<Monitor />} value="시스템 설정 테마 system" onSelect={() => run(() => applyTheme("system"))}>
                시스템 설정 따르기
              </Item>
            </Group>
          </Command.List>
          <div className="flex items-center gap-3 border-t border-border px-3 py-2 text-caption text-muted-foreground">
            <span className="flex items-center gap-1">
              <Kbd>↑</Kbd>
              <Kbd>↓</Kbd> 이동
            </span>
            <span className="flex items-center gap-1">
              <Kbd>
                <CornerDownLeft className="inline size-3" />
              </Kbd>
              열기
            </span>
          </div>
        </Command>
      )}
    </dialog>
  );
}

function Group({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <Command.Group
      heading={heading}
      className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-caption [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-muted-foreground"
    >
      {children}
    </Command.Group>
  );
}

function Item({ icon, value, hint, onSelect, children }: { icon: ReactNode; value: string; hint?: string; onSelect: () => void; children: ReactNode }) {
  return (
    <Command.Item
      value={value}
      onSelect={onSelect}
      className={cn(
        "flex h-9 cursor-default items-center gap-2.5 rounded-sm px-2 text-body select-none",
        "data-[selected=true]:bg-surface-muted [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted-foreground",
      )}
    >
      {icon}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {hint && <span className="shrink-0 font-mono text-caption text-muted-foreground">{hint}</span>}
    </Command.Item>
  );
}
