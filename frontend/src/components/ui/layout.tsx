import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "./cn";

/** DESIGN.md §8 PageHeader: title 20/600, one-line description, at most three actions on the right. */
export function PageHeader({
  title,
  description,
  actions,
  back,
  meta,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: { href: string; label: string };
  /** Badges / codes next to the title (detail pages). */
  meta?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("mb-6", className)}>
      {back && (
        <Link href={back.href} className="mb-2 inline-flex items-center gap-1 text-small text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-3.5" />
          {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-title font-semibold text-foreground">{title}</h1>
            {meta}
          </div>
          {description && <p className="mt-0.5 text-small text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}

export function SectionHeader({ title, description, actions, className }: { title: ReactNode; description?: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("mb-3 flex items-end gap-3", className)}>
      <div className="min-w-0 flex-1">
        <h2 className="text-heading font-semibold">{title}</h2>
        {description && <p className="text-small text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/** A bordered region (dashboard sections, settings groups). Tables and lists are not wrapped again. */
export function Panel({ title, actions, meta, children, className, bodyClassName, ...props }: Omit<HTMLAttributes<HTMLElement>, "title"> & { title?: ReactNode; actions?: ReactNode; meta?: ReactNode; bodyClassName?: string }) {
  return (
    <section className={cn("min-w-0 rounded-md border border-border bg-surface", className)} {...props}>
      {(title || actions) && (
        <div className="flex min-h-11 items-center gap-2 border-b border-border px-4 py-2">
          {title && <h2 className="text-body font-semibold">{title}</h2>}
          {meta}
          {actions && <div className="ml-auto flex items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  );
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return <kbd className={cn("rounded-xs border border-border bg-surface px-1 font-mono text-caption text-muted-foreground", className)}>{children}</kbd>;
}
