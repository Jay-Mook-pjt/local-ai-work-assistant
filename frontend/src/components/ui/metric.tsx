import Link from "next/link";
import type { ReactNode } from "react";
import { cn } from "./cn";

export type Metric = { label: string; value: ReactNode; sub?: ReactNode; href?: string; tone?: "default" | "warning" | "danger" | "success" };

const VALUE_TONE = { default: "text-foreground", warning: "text-warning-text", danger: "text-danger-text", success: "text-success-text" };

function Body({ m }: { m: Metric }) {
  return (
    <>
      <p className="truncate text-caption font-medium text-muted-foreground">{m.label}</p>
      <p className={cn("tabular mt-1 text-display font-semibold", VALUE_TONE[m.tone ?? "default"])}>{m.value}</p>
      {m.sub && <p className="mt-0.5 truncate text-caption text-muted-foreground">{m.sub}</p>}
    </>
  );
}

/** DESIGN.md §8 MetricCard: label · number · one sub line, no coloured icon tiles; a number links to its list. */
export function MetricCard({ metric, className }: { metric: Metric; className?: string }) {
  const cls = cn("block min-w-0 rounded-md border border-border bg-surface px-4 py-3", metric.href && "hover:border-border-strong", className);
  return metric.href ? (
    <Link href={metric.href} className={cls}>
      <Body m={metric} />
    </Link>
  ) : (
    <div className={cls}>
      <Body m={metric} />
    </div>
  );
}

/** Several metrics in one bordered strip, split by dividers (dashboard header). */
export function MetricStrip({ metrics, className }: { metrics: Metric[]; className?: string }) {
  return (
    <div className={cn("grid grid-cols-2 overflow-hidden rounded-md border border-border bg-surface sm:grid-cols-3 xl:grid-cols-6", className)}>
      {metrics.map((m) => {
        const inner = (
          <div className="h-full px-4 py-3">
            <Body m={m} />
          </div>
        );
        return (
          <div key={m.label} className="min-w-0 border-border not-first:border-l max-sm:[&:nth-child(odd)]:border-l-0 max-sm:[&:nth-child(n+3)]:border-t max-xl:sm:[&:nth-child(3n+1)]:border-l-0 max-xl:sm:[&:nth-child(n+4)]:border-t">
            {m.href ? (
              <Link href={m.href} className="block h-full hover:bg-surface-muted">
                {inner}
              </Link>
            ) : (
              inner
            )}
          </div>
        );
      })}
    </div>
  );
}
