import { CircleAlert, Inbox, Lock, RotateCw, SearchX, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./button";
import { cn } from "./cn";

/** DESIGN.md §8 EmptyState: 20px icon, one line, one action — no illustrations. */
export function EmptyState({
  title,
  description,
  action,
  kind = "empty",
  icon,
  className,
}: {
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  kind?: "empty" | "filtered" | "forbidden";
  icon?: LucideIcon;
  className?: string;
}) {
  const Icon = icon ?? { empty: Inbox, filtered: SearchX, forbidden: Lock }[kind];
  return (
    <div className={cn("flex flex-col items-center px-6 py-10 text-center", className)}>
      <Icon aria-hidden className="size-5 text-muted-foreground" />
      <p className="mt-2 text-body font-medium text-foreground">{title}</p>
      {description && <p className="mt-1 max-w-md text-small text-muted-foreground">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** What failed + retry + details folded away (DESIGN.md §8 ErrorState). */
export function ErrorState({ title = "불러오지 못했습니다", message, onRetry, detail, className }: { title?: string; message?: ReactNode; onRetry?: () => void; detail?: string; className?: string }) {
  return (
    <div role="alert" className={cn("flex flex-col items-center px-6 py-10 text-center", className)}>
      <CircleAlert aria-hidden className="size-5 text-danger" />
      <p className="mt-2 text-body font-medium">{title}</p>
      {message && <p className="mt-1 max-w-md text-small text-muted-foreground">{message}</p>}
      {onRetry && (
        <Button size="sm" className="mt-4" onClick={onRetry}>
          <RotateCw />
          다시 시도
        </Button>
      )}
      {detail && (
        <details className="mt-3 max-w-md text-left text-caption text-muted-foreground">
          <summary className="cursor-pointer">상세</summary>
          <pre className="mt-1 whitespace-pre-wrap font-mono">{detail}</pre>
        </details>
      )}
    </div>
  );
}

/** Inline message box (form errors, warnings, notices). */
export function Callout({ tone = "info", title, children, className }: { tone?: "info" | "success" | "warning" | "danger"; title?: ReactNode; children?: ReactNode; className?: string }) {
  const cls = {
    info: "border-info/30 bg-info-subtle text-info-text",
    success: "border-success/30 bg-success-subtle text-success-text",
    warning: "border-warning/30 bg-warning-subtle text-warning-text",
    danger: "border-danger/30 bg-danger-subtle text-danger-text",
  }[tone];
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={cn("rounded-sm border px-3 py-2.5 text-small", cls, className)}>
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className={cn(title && "mt-0.5", "text-foreground")}>{children}</div>}
    </div>
  );
}
