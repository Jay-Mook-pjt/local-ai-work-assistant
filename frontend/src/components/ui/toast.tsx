"use client";

import { Toaster as Sonner, toast } from "sonner";

/** Bottom-right results of saving / sending / deleting (DESIGN.md §11). Errors stay until closed. */
export function Toaster() {
  return (
    <Sonner
      position="bottom-right"
      closeButton
      toastOptions={{
        duration: 4000,
        classNames: {
          toast: "!rounded-md !border !border-border !bg-surface-raised !text-foreground !shadow-elevation-1 !font-sans !text-body",
          description: "!text-muted-foreground !text-small",
          error: "!text-danger-text",
          success: "[&_[data-icon]]:!text-success",
        },
      }}
    />
  );
}

export const notify = {
  success: (message: string, description?: string) => toast.success(message, { description }),
  error: (message: string, description?: string) => toast.error(message, { description, duration: Infinity }),
  info: (message: string, description?: string) => toast(message, { description }),
};
