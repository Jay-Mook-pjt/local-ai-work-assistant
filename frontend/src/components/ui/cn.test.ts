import { describe, expect, it } from "vitest";
import { cn } from "./cn";

describe("cn", () => {
  it("keeps a design-system font size next to a text colour", () => {
    expect(cn("text-display font-semibold", "text-foreground")).toBe("text-display font-semibold text-foreground");
    expect(cn("text-small text-muted-foreground")).toBe("text-small text-muted-foreground");
  });
  it("still lets a later size or colour win", () => {
    expect(cn("text-body", "text-caption")).toBe("text-caption");
    expect(cn("text-foreground", "text-danger-text")).toBe("text-danger-text");
    expect(cn("shadow-elevation-1", "shadow-elevation-2")).toBe("shadow-elevation-2");
  });
});
