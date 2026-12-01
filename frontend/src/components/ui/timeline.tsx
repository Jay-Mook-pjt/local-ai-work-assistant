import type { ReactNode } from "react";
import { cn } from "./cn";

export type TimelineItem = { id: string; time: string; title: ReactNode; meta?: ReactNode; tone?: "default" | "success" | "warning" | "danger" | "ai" };

const DOT = { default: "bg-border-strong", success: "bg-success", warning: "bg-warning", danger: "bg-danger", ai: "bg-ai" };

/** Dated events (milestones, schedule changes): time (tabular) · title · meta. */
export function Timeline({ items, className }: { items: TimelineItem[]; className?: string }) {
  return (
    <ol className={cn("relative space-y-3 pl-4 before:absolute before:top-1.5 before:bottom-1.5 before:left-[3px] before:w-px before:bg-border", className)}>
      {items.map((it) => (
        <li key={it.id} className="relative">
          <span aria-hidden className={cn("absolute top-1.5 -left-4 size-[7px] rounded-full ring-2 ring-surface", DOT[it.tone ?? "default"])} />
          <p className="text-body">
            <time className="tabular mr-2 text-small text-muted-foreground">{it.time}</time>
            {it.title}
          </p>
          {it.meta && <p className="text-caption text-muted-foreground">{it.meta}</p>}
        </li>
      ))}
    </ol>
  );
}

export type Activity = { id: string; actor: string; action: ReactNode; time: string; source?: ReactNode };

/** Who did what, when (approvals, status changes, AI runs). */
export function ActivityFeed({ items, className }: { items: Activity[]; className?: string }) {
  return (
    <ul className={cn("divide-y divide-border", className)}>
      {items.map((a) => (
        <li key={a.id} className="flex items-baseline gap-3 py-2 text-small">
          <time className="tabular w-24 shrink-0 text-caption text-muted-foreground">{a.time}</time>
          <p className="min-w-0 flex-1">
            <span className="font-medium">{a.actor}</span> <span className="text-foreground-secondary">{a.action}</span>
          </p>
          {a.source}
        </li>
      ))}
    </ul>
  );
}
