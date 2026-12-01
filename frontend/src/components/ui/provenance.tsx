import { CircleAlert, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "./badge";
import { cn } from "./cn";

// DESIGN.md §2.3 — where a value comes from. AI output is told apart by shape (dashed) and label, not only colour.
export type Source = "confirmed" | "record" | "minutes" | "ai" | "unknown";

const LABEL: Record<Source, string> = { confirmed: "확정", record: "기록 기준", minutes: "회의록 기준", ai: "AI 추정", unknown: "미확인" };

export function ProvenanceTag({ source, label, className }: { source: Source; label?: string; className?: string }) {
  const text = label ?? LABEL[source];
  if (source === "ai") return <Badge tone="ai" icon={<Sparkles />} className={className}>{text}</Badge>;
  if (source === "unknown")
    return (
      <span className={cn("inline-flex items-center gap-1 whitespace-nowrap text-caption font-medium text-warning-text", className)}>
        <CircleAlert aria-hidden className="size-3" />
        {text}
      </span>
    );
  if (source === "confirmed") return <Badge tone="success" dot className={className}>{text}</Badge>;
  return <Badge tone="outline" className={className}>{text}</Badge>;
}

/** A block of AI output awaiting a person's decision: dashed border, AI label, the person's actions next to it. */
export function AiSuggestion({ title = "AI 제안 · 승인 전", children, actions, className }: { title?: string; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("rounded-sm border border-dashed border-ai bg-ai-subtle px-3 py-2.5", className)}>
      <p className="flex items-center gap-1.5 text-caption font-medium text-ai-text">
        <Sparkles aria-hidden className="size-3.5" />
        {title}
      </p>
      <div className="mt-1.5 text-body text-foreground">{children}</div>
      {actions && <div className="mt-2 flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

/** Link back to the meeting a fact came from (`11.25 회의 ↗`). */
export function SourceLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} className="whitespace-nowrap text-caption font-medium text-primary hover:underline">
      {children} ↗
    </a>
  );
}
