import { Badge, type Tone } from "./badge";

/**
 * One place that maps a status key to its colour and label (DESIGN.md §8 StatusIndicator). Domain modules pass their
 * own label tables (they already exist in lib/*); the tone follows the meaning: done → success, running → info,
 * waiting/draft → neutral, attention → warning, failed/late → danger.
 */
export const STATUS_TONE: Record<string, Tone> = {
  // generic
  DONE: "success", COMPLETED: "success", APPROVED: "success", VERIFIED: "success", CLOSED: "success", FINAL: "success", SENT: "success", PASS: "success", RESOLVED: "success", IMPLEMENTED: "success",
  RUNNING: "info", PROCESSING: "info", IN_PROGRESS: "info", ANALYZING: "info", WRITING: "info", SUBMITTED: "info", OPEN: "info", ACTIVE: "info",
  PENDING: "neutral", QUEUED: "neutral", TODO: "neutral", DRAFT: "neutral", PLANNED: "neutral", NEW: "neutral", NOT_RUN: "neutral", PLANNING: "neutral", ARCHIVED: "neutral", WITHDRAWN: "neutral", CANCELLED: "neutral", CANCELED: "neutral", DEFERRED: "neutral",
  REVIEW: "warning", ON_HOLD: "warning", BLOCKED: "warning", REOPENED: "warning", WAITING: "warning", NEEDS_REVIEW: "warning",
  FAILED: "danger", FAIL: "danger", REJECTED: "danger", OVERDUE: "danger", ERROR: "danger",
};

export function toneOf(status: string | null | undefined): Tone {
  return (status && STATUS_TONE[status.toUpperCase()]) || "neutral";
}

export function StatusBadge({ status, label, tone, className }: { status: string; label?: string; tone?: Tone; className?: string }) {
  return (
    <Badge tone={tone ?? toneOf(status)} dot className={className}>
      {label ?? status}
    </Badge>
  );
}

/** Dot + text, for dense rows where a filled badge is too loud. */
export function StatusDot({ tone = "neutral", children }: { tone?: Tone; children: React.ReactNode }) {
  const color: Record<Tone, string> = { neutral: "bg-neutral", primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-danger", info: "bg-info", ai: "bg-ai", outline: "bg-muted-foreground" };
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-small text-foreground-secondary">
      <span aria-hidden className={`size-2 rounded-full ${color[tone]}`} />
      {children}
    </span>
  );
}
