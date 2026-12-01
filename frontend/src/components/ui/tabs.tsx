"use client";

import { useRef, type KeyboardEvent } from "react";
import { cn } from "./cn";

export type TabItem<T extends string> = { id: T; label: string; count?: number; disabled?: boolean };

/**
 * DESIGN.md §8 Tabs. `underline` for page sections (at most 7 — use group + sub tabs beyond that, §9.4),
 * `segmented` for switching a view. Arrow keys move between tabs (WAI-ARIA tabs pattern, manual activation).
 */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  variant = "underline",
  label,
  className,
}: {
  tabs: TabItem<T>[];
  value: T;
  onChange: (id: T) => void;
  variant?: "underline" | "segmented";
  label?: string;
  className?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, i: number) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step && e.key !== "Home" && e.key !== "End") return;
    e.preventDefault();
    const n = tabs.length;
    let j = e.key === "Home" ? 0 : e.key === "End" ? n - 1 : (i + step + n) % n;
    for (let k = 0; k < n && tabs[j]?.disabled; k++) j = (j + (step || 1) + n) % n;
    refs.current[j]?.focus();
  };
  return (
    <div
      role="tablist"
      aria-label={label}
      className={cn(
        variant === "underline" ? "flex gap-1 overflow-x-auto overflow-y-hidden border-b border-border [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" : "inline-flex gap-0.5 rounded-sm border border-border bg-surface-muted p-0.5",
        className,
      )}
    >
      {tabs.map((t, i) => {
        const active = t.id === value;
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            tabIndex={active ? 0 : -1}
            disabled={t.disabled}
            onKeyDown={(e) => onKey(e, i)}
            onClick={() => onChange(t.id)}
            className={cn(
              "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap text-body font-medium transition-colors disabled:opacity-50",
              variant === "underline"
                ? cn("-mb-px h-9 border-b-2 px-2.5", active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")
                : cn("h-7 rounded-xs px-2.5 text-small", active ? "bg-surface text-foreground shadow-elevation-1" : "text-muted-foreground hover:text-foreground"),
            )}
          >
            {t.label}
            {t.count !== undefined && (
              <span className={cn("tabular rounded-xs px-1 text-caption", active ? "bg-primary-subtle text-primary" : "bg-surface-muted text-muted-foreground")}>{t.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
