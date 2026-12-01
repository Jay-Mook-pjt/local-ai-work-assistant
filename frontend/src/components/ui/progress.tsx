import { cn } from "./cn";

type Segment = { value: number; tone: "primary" | "success" | "info" | "warning" | "danger" | "neutral"; label: string };
const BG = { primary: "bg-primary", success: "bg-success", info: "bg-info", warning: "bg-warning", danger: "bg-danger", neutral: "bg-neutral/40" };

/** 0–100. Always shown with its number (DESIGN.md §8 ProgressBar). */
export function ProgressBar({ value, tone = "primary", label, showValue = true, className }: { value: number; tone?: Segment["tone"]; label?: string; showValue?: boolean; className?: string }) {
  const v = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div className={cn("flex items-center gap-2", className)}>
      <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={v} aria-label={label} className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-muted">
        <div className={cn("h-full rounded-full transition-[width] duration-300", BG[tone])} style={{ width: `${v}%` }} />
      </div>
      {showValue && <span className="tabular w-9 text-right text-caption text-muted-foreground">{v}%</span>}
    </div>
  );
}

/** One bar split by status (done / running / waiting / late), with a text legend for colour-blind users. */
export function SegmentedBar({ segments, label, className }: { segments: Segment[]; label: string; className?: string }) {
  const total = segments.reduce((s, x) => s + x.value, 0) || 1;
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-surface-muted", className)} role="img" aria-label={`${label}: ${segments.map((s) => `${s.label} ${s.value}`).join(", ")}`}>
      <div className="flex h-full">
        {segments.map((s) => (s.value ? <div key={s.label} className={BG[s.tone]} style={{ width: `${(s.value / total) * 100}%` }} /> : null))}
      </div>
    </div>
  );
}
