"use client";

import { Search, X } from "lucide-react";
import { forwardRef, useEffect, useRef, type InputHTMLAttributes, type ReactNode } from "react";
import { Button } from "./button";
import { cn } from "./cn";

/** Search box with a clear button; `/` focuses it when `slashShortcut` is set (DESIGN.md §11). */
export const SearchBar = forwardRef<HTMLInputElement, Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value"> & { value: string; onValueChange: (v: string) => void; slashShortcut?: boolean }>(
  function SearchBar({ value, onValueChange, slashShortcut, className, placeholder = "검색", ...props }, outerRef) {
    const inner = useRef<HTMLInputElement | null>(null);
    useEffect(() => {
      if (!slashShortcut) return;
      const onKey = (e: KeyboardEvent) => {
        const t = e.target as HTMLElement | null;
        if (e.key === "/" && !e.metaKey && !e.ctrlKey && !(t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) {
          e.preventDefault();
          inner.current?.focus();
        }
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
    }, [slashShortcut]);
    return (
      <div className={cn("relative w-full max-w-sm", className)}>
        <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <input
          ref={(el) => {
            inner.current = el;
            if (typeof outerRef === "function") outerRef(el);
            else if (outerRef) outerRef.current = el;
          }}
          type="search"
          value={value}
          onChange={(e) => onValueChange(e.target.value)}
          placeholder={placeholder}
          className="h-8 w-full rounded-sm border border-border-strong bg-surface pr-8 pl-8 text-body text-foreground placeholder:text-muted-foreground focus:border-primary focus:ring-2 focus:ring-[var(--focus-ring)] focus:outline-none [&::-webkit-search-cancel-button]:hidden"
          {...props}
        />
        {value ? (
          <button type="button" aria-label="검색어 지우기" onClick={() => onValueChange("")} className="absolute top-1/2 right-1.5 grid size-5 -translate-y-1/2 place-items-center rounded-xs text-muted-foreground hover:bg-surface-muted">
            <X className="size-3.5" />
          </button>
        ) : (
          slashShortcut && <kbd className="pointer-events-none absolute top-1/2 right-2 -translate-y-1/2 rounded-xs border border-border px-1 font-mono text-caption text-muted-foreground">/</kbd>
        )}
      </div>
    );
  },
);

export type ActiveFilter = { key: string; label: string; value: string };

/** Active filters as removable chips (`[상태: 미완료 ✕]`) + the controls to add more + reset. */
export function FilterBar({ filters, onRemove, onReset, children, className }: { filters: ActiveFilter[]; onRemove: (key: string) => void; onReset?: () => void; children?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-2", className)}>
      {children}
      {filters.map((f) => (
        <span key={f.key} className="inline-flex h-7 items-center gap-1 rounded-sm border border-border-strong bg-surface pr-1 pl-2 text-small">
          <span className="text-muted-foreground">{f.label}:</span>
          <span className="font-medium">{f.value}</span>
          <button type="button" aria-label={`${f.label} 필터 해제`} onClick={() => onRemove(f.key)} className="grid size-5 place-items-center rounded-xs text-muted-foreground hover:bg-surface-muted hover:text-foreground">
            <X className="size-3.5" />
          </button>
        </span>
      ))}
      {onReset && filters.length > 0 && (
        <Button variant="ghost" size="sm" onClick={onReset}>
          초기화
        </Button>
      )}
    </div>
  );
}
