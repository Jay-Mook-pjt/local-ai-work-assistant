import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// tailwind-merge has to know the design system's own scales (globals.css @theme), otherwise it takes `text-display`
// for a colour and drops it next to `text-foreground`.
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["caption", "small", "body", "heading", "title", "display"],
      shadow: ["elevation-1", "elevation-2"],
    },
  },
});

/** Joins class names; later Tailwind classes win over earlier conflicting ones (`cn("px-2", cond && "px-4")`). */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
