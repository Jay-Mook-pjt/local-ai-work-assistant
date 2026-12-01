"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { IconButton } from "./button";
import { cn } from "./cn";

// DESIGN.md §8 Dialog / Sheet. Built on the native <dialog> (showModal): the browser traps focus, makes the page
// behind inert, closes on Esc and puts it in the top layer. The effect cleanup closes it when the router keeps a page
// hidden (cacheComponents), so a hidden page never leaves an invisible modal blocking the visible one.

type Base = {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  /** Buttons, right-aligned: cancel first, the main action last. */
  footer?: ReactNode;
  /** Prevent Esc / backdrop from closing (e.g. while saving). */
  dismissible?: boolean;
  className?: string;
};

/** Opens / closes a native <dialog> as a modal (focus trap, Esc, inert page) in step with `open`. */
export function useModal(open: boolean) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
    return () => {
      if (d.open) d.close();
    };
  }, [open]);
  return ref;
}

const SIZES = { sm: "w-[min(92vw,400px)]", md: "w-[min(92vw,560px)]", lg: "w-[min(94vw,720px)]" } as const;

export function Dialog({ open, onClose, title, description, children, footer, dismissible = true, size = "md", className }: Base & { size?: keyof typeof SIZES }) {
  const ref = useModal(open);
  const titleId = useId();
  const descId = useId();
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      aria-describedby={description ? descId : undefined}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissible) onClose();
      }}
      onClick={(e) => {
        // a click on the backdrop lands on the <dialog> element itself
        if (dismissible && e.target === e.currentTarget) onClose();
      }}
      className={cn(
        "m-auto max-h-[min(88vh,900px)] overflow-hidden rounded-md border border-border bg-surface-raised p-0 text-foreground shadow-elevation-2 backdrop:bg-overlay",
        SIZES[size],
        className,
      )}
    >
      {open && (
        <div className="flex max-h-[min(88vh,900px)] flex-col">
          <header className="flex items-start gap-3 border-b border-border px-5 py-4">
            <div className="min-w-0 flex-1">
              <h2 id={titleId} className="text-heading font-semibold">
                {title}
              </h2>
              {description && (
                <p id={descId} className="mt-0.5 text-small text-muted-foreground">
                  {description}
                </p>
              )}
            </div>
            {dismissible && <IconButton label="닫기" size="icon-sm" onClick={onClose} className="-mr-1.5 -mt-0.5"><X /></IconButton>}
          </header>
          {children && <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>}
          {footer && <footer className="flex flex-wrap justify-end gap-2 border-t border-border px-5 py-3">{footer}</footer>}
        </div>
      )}
    </dialog>
  );
}

/** Side panel for a row's details / editing (Attio-style). Same native-dialog behaviour as Dialog. */
export function Sheet({ open, onClose, title, description, children, footer, dismissible = true, width = "md", className }: Base & { width?: "md" | "lg" }) {
  const ref = useModal(open);
  const titleId = useId();
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        if (dismissible) onClose();
      }}
      onClick={(e) => {
        if (dismissible && e.target === e.currentTarget) onClose();
      }}
      className={cn(
        "m-0 ml-auto h-dvh max-h-dvh w-full max-w-full border-l border-border bg-surface-raised p-0 text-foreground shadow-elevation-2 backdrop:bg-overlay sm:w-[480px]",
        width === "lg" && "sm:w-[640px]",
        className,
      )}
    >
      {open && (
        <div className="flex h-full flex-col">
          <header className="flex items-start gap-3 border-b border-border px-5 py-4">
            <div className="min-w-0 flex-1">
              <h2 id={titleId} className="text-heading font-semibold">
                {title}
              </h2>
              {description && <p className="mt-0.5 text-small text-muted-foreground">{description}</p>}
            </div>
            <IconButton label="닫기" size="icon-sm" onClick={onClose} className="-mr-1.5 -mt-0.5">
              <X />
            </IconButton>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
          {footer && <footer className="flex flex-wrap justify-end gap-2 border-t border-border px-5 py-3">{footer}</footer>}
        </div>
      )}
    </dialog>
  );
}
