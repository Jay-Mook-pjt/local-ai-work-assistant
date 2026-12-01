import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "./cn";

// DESIGN.md §8 Badge: 20px high, caption text, -subtle background + -text colour; status badges carry a dot.
export const badgeVariants = cva(
  "inline-flex h-5 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xs border px-1.5 text-caption font-medium",
  {
    variants: {
      tone: {
        neutral: "border-transparent bg-neutral-subtle text-neutral-text",
        primary: "border-transparent bg-primary-subtle text-primary",
        success: "border-transparent bg-success-subtle text-success-text",
        warning: "border-transparent bg-warning-subtle text-warning-text",
        danger: "border-transparent bg-danger-subtle text-danger-text",
        info: "border-transparent bg-info-subtle text-info-text",
        ai: "border-dashed border-ai bg-ai-subtle text-ai-text",
        outline: "border-border-strong bg-transparent text-foreground-secondary",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);

export type Tone = NonNullable<VariantProps<typeof badgeVariants>["tone"]>;

const DOT: Record<Tone, string> = {
  neutral: "bg-neutral",
  primary: "bg-primary",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-danger",
  info: "bg-info",
  ai: "bg-ai",
  outline: "bg-muted-foreground",
};

export function Badge({
  tone,
  dot,
  icon,
  className,
  children,
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: Tone; dot?: boolean; icon?: ReactNode }) {
  return (
    <span className={cn(badgeVariants({ tone }), className)} {...props}>
      {dot && <span aria-hidden className={cn("size-1.5 rounded-full", DOT[tone ?? "neutral"])} />}
      {icon && <span aria-hidden className="[&_svg]:size-3">{icon}</span>}
      {children}
    </span>
  );
}
