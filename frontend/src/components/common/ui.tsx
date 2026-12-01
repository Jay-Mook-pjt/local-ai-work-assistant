"use client";

import Link from "next/link";
import { useEffect, useRef, type ButtonHTMLAttributes, type ComponentProps, type ReactNode } from "react";
import { Icon, type IconName } from "@/components/common/Icon";
import {
  Badge as UIBadge,
  Button as UIButton,
  PageHeader as UIPageHeader,
  ProgressBar as UIProgress,
  ProvenanceTag,
  Spinner as UISpinner,
  Tabs as UITabs,
  buttonVariants,
  cn,
  type Tone,
} from "@/components/ui";
import { ACTION_STATUS_LABEL, JOB_STATUS_LABEL } from "@/lib/format";
import type { ActionStatus, JobStatus } from "@/types/meeting";
import { UNKNOWN } from "@/types/meeting";

// Legacy screen API (props unchanged since before the renewal), drawn with the design-system components
// (components/ui, DESIGN.md §8). New screens import from "@/components/ui" directly.
const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  variant = "primary",
  icon,
  loading,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; icon?: IconName; loading?: boolean }) {
  return (
    <UIButton {...rest} variant={variant} loading={loading} className={className}>
      {!loading && icon && <Icon name={icon} />}
      {children}
    </UIButton>
  );
}

export function LinkButton({
  variant = "primary",
  icon,
  className,
  children,
  ...rest
}: ComponentProps<typeof Link> & { variant?: Variant; icon?: IconName }) {
  return (
    <Link {...rest} className={cn(buttonVariants({ variant }), className)}>
      {icon && <Icon name={icon} />}
      {children}
    </Link>
  );
}

export function Card({ title, action, children, className }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("card min-w-0", className)}>
      {(title || action) && (
        <header className="flex min-h-11 items-center justify-between gap-2 border-b border-border px-4 py-2">
          <h2 className="text-body font-semibold">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return <UIPageHeader title={title} description={description} actions={actions} />;
}

const JOB_TONE: Record<JobStatus, Tone> = {
  PENDING: "neutral",
  UPLOADED: "info",
  PREPROCESSING: "info",
  TRANSCRIBING: "info",
  ANALYZING: "info",
  GENERATING: "info",
  COMPLETED: "success",
  FAILED: "danger",
};

/** Shape only; colour comes from the caller's classes (older screens) — new screens use StatusBadge / ui Badge. */
export function Badge({ className, children }: { className?: string; children: ReactNode }) {
  return <span className={cx("inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-xs px-1.5 text-caption font-medium", className)}>{children}</span>;
}

export function JobStatusBadge({ status }: { status: JobStatus }) {
  const active = status !== "COMPLETED" && status !== "FAILED" && status !== "PENDING";
  return (
    <UIBadge tone={JOB_TONE[status]} dot={!active}>
      {active && <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-current" />}
      {JOB_STATUS_LABEL[status]}
    </UIBadge>
  );
}

const ACTION_TONE: Record<ActionStatus, Tone> = {
  PENDING: "neutral",
  IN_PROGRESS: "info",
  DONE: "success",
  COMPLETED: "success",
  DELAYED: "danger",
  ON_HOLD: "warning",
  CANCELLED: "outline",
  UNKNOWN: "warning",
};

export function ActionStatusBadge({ status }: { status: ActionStatus }) {
  return (
    <UIBadge tone={ACTION_TONE[status]} dot className={status === "CANCELLED" ? "line-through" : undefined}>
      {ACTION_STATUS_LABEL[status]}
    </UIBadge>
  );
}

/** Renders a value, highlighting the "미확인" sentinel so it is never mistaken for real data (DESIGN.md §2.3). */
export function MaybeUnknown({ value }: { value: string }) {
  if (!value || value === UNKNOWN) return <ProvenanceTag source="unknown" label={UNKNOWN} />;
  return <>{value}</>;
}

export function ProgressBar({ value, failed }: { value: number; failed?: boolean }) {
  return <UIProgress value={value} tone={failed ? "danger" : "primary"} showValue={false} />;
}

export function Spinner({ className = "h-5 w-5" }: { className?: string }) {
  return <UISpinner className={className} />;
}

export function Loading({ label = "불러오는 중…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-12 text-small text-muted-foreground">
      <UISpinner className="size-4" /> {label}
    </div>
  );
}

export function EmptyState({ icon = "file", title, description, action }: { icon?: IconName; title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      <Icon name={icon} className="size-5 text-muted-foreground" />
      <p className="mt-2 text-body font-medium">{title}</p>
      {description && <p className="mt-1 max-w-md text-small text-muted-foreground">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Alert({ tone = "error", title, children }: { tone?: "error" | "warning" | "info" | "success"; title?: string; children?: ReactNode }) {
  const tones = {
    error: "border-danger/30 bg-danger-subtle text-danger-text",
    warning: "border-warning/30 bg-warning-subtle text-warning-text",
    info: "border-info/30 bg-info-subtle text-info-text",
    success: "border-success/30 bg-success-subtle text-success-text",
  };
  const icon: IconName = tone === "success" ? "check" : "alert";
  return (
    <div className={cx("flex gap-2.5 rounded-sm border px-3 py-2.5 text-small", tones[tone])} role={tone === "error" ? "alert" : "status"}>
      <Icon name={icon} className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={cx(title && "mt-0.5", "text-foreground")}>{children}</div>}
      </div>
    </div>
  );
}

export function Field({ label, required, hint, error, children, htmlFor }: { label: string; required?: boolean; hint?: string; error?: string; children: ReactNode; htmlFor?: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-small font-medium">
        {label}
        {required && <span className="ml-0.5 text-danger-text">*</span>}
      </label>
      {children}
      {error ? <p className="text-caption text-danger-text">{error}</p> : hint && <p className="text-caption text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (id: T) => void }) {
  return <UITabs tabs={tabs} value={value} onChange={onChange} />;
}

/** Modal confirmation built on the native <dialog> element. */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel = "확인",
  tone = "primary",
  loading,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  children?: ReactNode;
  confirmLabel?: string;
  tone?: "primary" | "danger";
  loading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
    // A page kept hidden by the router (cacheComponents) must not leave an invisible modal blocking the visible page.
    return () => {
      if (d.open) d.close();
    };
  }, [open]);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        onCancel();
      }}
      className="m-auto w-[min(92vw,400px)] rounded-md border border-border bg-surface-raised p-0 text-foreground shadow-elevation-2 backdrop:bg-overlay"
    >
      <div className="p-5">
        <h3 className="text-heading font-semibold">{title}</h3>
        {children && <div className="mt-1.5 text-small text-muted-foreground">{children}</div>}
      </div>
      <div className="flex justify-end gap-2 border-t border-border px-5 py-3">
        <Button variant="secondary" onClick={onCancel} disabled={loading}>
          취소
        </Button>
        <Button variant={tone === "danger" ? "danger" : "primary"} onClick={onConfirm} loading={loading}>
          {confirmLabel}
        </Button>
      </div>
    </dialog>
  );
}

export { cx };
