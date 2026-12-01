"use client";

import { ArrowUpRight, CircleAlert, Info, TriangleAlert } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { ErrorState, ListSkeleton, Panel, Skeleton, cn } from "@/components/ui";
import { dueLabel } from "@/lib/workspaceView";
import type { Attention } from "@/types/workspace";

// Shared pieces of the dashboards (PM dashboard in app/page.tsx and the role dashboards of PHASE 3).

export function More({ href, label = "전체 보기" }: { href: string; label?: string }) {
  return (
    <Link href={href} className="inline-flex items-center gap-0.5 text-small font-medium text-primary hover:underline">
      {label}
      <ArrowUpRight className="size-3.5" aria-hidden />
    </Link>
  );
}

export function Row({ children, href, className }: { children: ReactNode; href?: string; className?: string }) {
  const cls = cn("flex min-h-11 items-center gap-3 px-4 py-2 text-body", href && "hover:bg-surface-muted", className);
  return href ? (
    <Link href={href} className={cls}>
      {children}
    </Link>
  ) : (
    <div className={cls}>{children}</div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-4 py-6 text-center text-small text-muted-foreground">{children}</p>;
}

export function Due({ due, today }: { due: string | null; today: string }) {
  const l = dueLabel(due, today);
  if (!l) return <span className="text-small text-muted-foreground">마감 없음</span>;
  return (
    <span className={cn("tabular shrink-0 text-small font-medium", l.tone === "danger" ? "text-danger-text" : l.tone === "warning" ? "text-warning-text" : "text-muted-foreground")}>
      {l.text}
    </span>
  );
}

const ATTN_ICON = { danger: CircleAlert, warning: TriangleAlert, info: Info };
const ATTN_TONE = { danger: "text-danger", warning: "text-warning", info: "text-info" };

/** Rule-based checks ("확인 필요"): computed from records, not by the AI. */
export function AttentionList({ items, empty }: { items: Attention[]; empty: string }) {
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <>
      {items.map((a) => {
        const Icon = ATTN_ICON[a.tone];
        return (
          <Row key={a.text} href={a.href}>
            <Icon className={cn("size-4 shrink-0", ATTN_TONE[a.tone])} aria-hidden />
            <span className="min-w-0 flex-1 truncate">{a.text}</span>
            <ArrowUpRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          </Row>
        );
      })}
    </>
  );
}

export function DashboardLoading() {
  return (
    <div className="space-y-6" aria-busy="true">
      <Skeleton className="h-[88px] w-full rounded-md" />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel>
          <ListSkeleton rows={5} />
        </Panel>
        <Panel>
          <ListSkeleton rows={4} />
        </Panel>
      </div>
    </div>
  );
}

export function DashboardError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <Panel>
      <ErrorState message={message} onRetry={onRetry} />
    </Panel>
  );
}

/** "기준 12.01 · 보험 청약 시스템 구축" / "· 전체 프로젝트 3개" */
export function scopeText(today: string | undefined, projects: { name: string }[] | undefined, current: { name: string } | null): string {
  const date = today ? `기준 ${today.replaceAll("-", ".")}` : "";
  const where = current ? current.name : projects ? `볼 수 있는 프로젝트 ${projects.length}개` : "";
  return [date, where].filter(Boolean).join(" · ");
}
