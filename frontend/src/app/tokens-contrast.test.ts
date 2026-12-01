import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// PHASE 8 (DESIGN.md §12): every text token pair the screens use must reach WCAG AA (4.5:1) in light and dark mode.
// Reads the colours straight from globals.css, so a token change that drops below AA fails here.
const css = readFileSync(fileURLToPath(new URL("./globals.css", import.meta.url)), "utf8");

function tokens(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  const body = css.slice(start, css.indexOf("\n}", start));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const SURFACES = ["background", "surface", "surface-muted"];
const PAIRS: [string, string][] = [
  ...["foreground", "foreground-secondary", "muted-foreground"].flatMap((fg) => SURFACES.map((bg): [string, string] => [fg, bg])),
  ["muted-foreground", "primary-subtle"],
  ["primary", "surface"],
  ["primary", "primary-subtle"],
  ["primary-foreground", "primary"],
  // role-based workspace PHASE 5–8: text on tinted panels (AI suggestion, question bubble / current case, defect form)
  ["foreground", "ai-subtle"],
  ["foreground", "primary-subtle"],
  ["foreground", "danger-subtle"],
  ["muted-foreground", "danger-subtle"],
  ["danger-foreground", "danger"],
  ...["success", "warning", "danger", "info", "ai", "neutral"].flatMap((k): [string, string][] => [
    [`${k}-text`, `${k}-subtle`],
    [`${k}-text`, "surface"],
  ]),
];

describe.each([
  ["light", ":root"],
  ["dark", ":root.dark"],
])("%s theme text contrast", (_name, selector) => {
  const t = tokens(selector);
  it.each(PAIRS)("%s on %s ≥ 4.5:1", (fg, bg) => {
    expect(t[fg], fg).toBeDefined();
    expect(t[bg], bg).toBeDefined();
    expect(contrast(t[fg], t[bg])).toBeGreaterThanOrEqual(4.5);
  });
});

it("contrast() matches known values", () => {
  expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 5);
  expect(contrast("#777777", "#ffffff")).toBeCloseTo(4.48, 2);
});
