import { cva, type VariantProps } from "class-variance-authority";
import { Slot } from "radix-ui";
import { forwardRef, type ButtonHTMLAttributes } from "react";
import { cn } from "./cn";
import { Spinner } from "./spinner";

// DESIGN.md §8 Button: one primary per area; height sm 28 · md 32 · lg 40; never wraps.
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-sm border text-body font-medium transition-colors duration-150 " +
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--focus-ring)] disabled:pointer-events-none disabled:opacity-55 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "border-transparent bg-primary text-primary-foreground hover:bg-primary-hover",
        secondary: "border-border-strong bg-surface text-foreground hover:bg-surface-muted",
        ghost: "border-transparent bg-transparent text-foreground-secondary hover:bg-surface-muted hover:text-foreground",
        danger: "border-transparent bg-danger text-danger-foreground hover:bg-danger-text",
        "danger-outline": "border-border-strong bg-surface text-danger-text hover:bg-danger-subtle",
        link: "h-auto border-transparent bg-transparent px-0 text-primary underline-offset-4 hover:underline",
      },
      size: {
        sm: "h-7 px-2.5 text-small",
        md: "h-8 px-3",
        lg: "h-10 px-4",
        icon: "size-8 p-0",
        "icon-sm": "size-7 p-0",
      },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof buttonVariants> & {
    /** Renders the child element (e.g. a Next.js <Link>) with the button look. */
    asChild?: boolean;
    loading?: boolean;
  };

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant, size, asChild, loading, disabled, children, type, ...props },
  ref,
) {
  if (asChild) {
    return (
      <Slot.Root ref={ref} className={cn(buttonVariants({ variant, size }), className)} {...props}>
        {children}
      </Slot.Root>
    );
  }
  return (
    <button
      ref={ref}
      type={type ?? "button"}
      className={cn(buttonVariants({ variant, size }), className)}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && <Spinner className="size-4" />}
      {children}
    </button>
  );
});

/** Icon-only button: `label` becomes aria-label and the tooltip text (title). */
export const IconButton = forwardRef<HTMLButtonElement, Omit<ButtonProps, "asChild"> & { label: string }>(function IconButton(
  { label, variant = "ghost", size = "icon", ...props },
  ref,
) {
  return <Button ref={ref} variant={variant} size={size} aria-label={label} title={label} {...props} />;
});
