"use client";

import { DropdownMenu as DM, Popover as PO, Tooltip as TT } from "radix-ui";
import type { ComponentProps, ReactNode } from "react";
import { cn } from "./cn";

const floating = "z-50 rounded-md border border-border bg-surface-raised text-foreground shadow-elevation-1";

// ---- DropdownMenu ---------------------------------------------------------------------------------------------
export const DropdownMenu = DM.Root;
export const DropdownMenuTrigger = DM.Trigger;
export const DropdownMenuGroup = DM.Group;

export function DropdownMenuContent({ className, sideOffset = 4, align = "end", ...props }: ComponentProps<typeof DM.Content>) {
  return (
    <DM.Portal>
      <DM.Content sideOffset={sideOffset} align={align} className={cn(floating, "min-w-44 p-1", className)} {...props} />
    </DM.Portal>
  );
}

export function DropdownMenuItem({ className, danger, ...props }: ComponentProps<typeof DM.Item> & { danger?: boolean }) {
  return (
    <DM.Item
      className={cn(
        "flex h-8 cursor-default items-center gap-2 rounded-sm px-2 text-body outline-none select-none [&_svg]:size-4 [&_svg]:text-muted-foreground",
        "data-[highlighted]:bg-surface-muted data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        danger && "text-danger-text [&_svg]:text-danger-text",
        className,
      )}
      {...props}
    />
  );
}

export function DropdownMenuCheckboxItem({ className, children, ...props }: ComponentProps<typeof DM.CheckboxItem>) {
  return (
    <DM.CheckboxItem
      className={cn("flex h-8 cursor-default items-center gap-2 rounded-sm pr-2 pl-7 text-body outline-none select-none data-[highlighted]:bg-surface-muted relative", className)}
      {...props}
    >
      <DM.ItemIndicator className="absolute left-2 text-primary">✓</DM.ItemIndicator>
      {children}
    </DM.CheckboxItem>
  );
}

export function DropdownMenuLabel({ className, ...props }: ComponentProps<typeof DM.Label>) {
  return <DM.Label className={cn("px-2 py-1.5 text-caption font-medium text-muted-foreground", className)} {...props} />;
}

export function DropdownMenuSeparator({ className, ...props }: ComponentProps<typeof DM.Separator>) {
  return <DM.Separator className={cn("-mx-1 my-1 h-px bg-border", className)} {...props} />;
}

// ---- Popover --------------------------------------------------------------------------------------------------
export const Popover = PO.Root;
export const PopoverTrigger = PO.Trigger;
export function PopoverContent({ className, sideOffset = 4, align = "start", ...props }: ComponentProps<typeof PO.Content>) {
  return (
    <PO.Portal>
      <PO.Content sideOffset={sideOffset} align={align} className={cn(floating, "w-72 p-3", className)} {...props} />
    </PO.Portal>
  );
}

// ---- Tooltip --------------------------------------------------------------------------------------------------
export const TooltipProvider = TT.Provider;

export function Tooltip({ content, children, side = "top" }: { content: ReactNode; children: ReactNode; side?: "top" | "right" | "bottom" | "left" }) {
  return (
    <TT.Root delayDuration={300}>
      <TT.Trigger asChild>{children}</TT.Trigger>
      <TT.Portal>
        <TT.Content side={side} sideOffset={6} className="z-50 max-w-64 rounded-sm bg-foreground px-2 py-1 text-caption text-background">
          {content}
        </TT.Content>
      </TT.Portal>
    </TT.Root>
  );
}
