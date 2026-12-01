// DESIGN.md §14 check: screens use design tokens, not raw Tailwind palette steps, hex colours or dark: variants.
// Files already moved to the design system (STRICT) must have none; the rest is reported so the count can only go
// down while the renewal proceeds (PHASE 3–7). Run: npm run check:tokens
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = new URL("../src/", import.meta.url).pathname;
const STRICT = ["components/ui/", "components/layout/", "components/workspace/", "app/design-system/", "app/page.tsx", "app/projects/page.tsx", "app/tasks/page.tsx", "app/meetings/page.tsx", "components/common/Icon.tsx"];
const PALETTE = /\b(?:bg|text|border|ring|outline|from|to|via|divide|fill|stroke|decoration|placeholder|caret|accent|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}\b/g;
const DARK = /\bdark:[\w[\]/.:-]+/g;
const HEX = /#[0-9a-fA-F]{6}\b/g;
const SIZE = /\btext-\[\d+px\]/g;

function* files(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) yield* files(p);
    else if (/\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name)) yield p;
  }
}

let strictErrors = 0;
const legacy = [];
for (const f of files(ROOT)) {
  const rel = relative(ROOT, f);
  const src = readFileSync(f, "utf8");
  const n = { palette: (src.match(PALETTE) ?? []).length, dark: (src.match(DARK) ?? []).length, hex: (src.match(HEX) ?? []).length, size: (src.match(SIZE) ?? []).length };
  const total = n.palette + n.dark + n.hex + n.size;
  if (!total) continue;
  if (STRICT.some((s) => rel.startsWith(s))) {
    strictErrors += total;
    console.error(`✗ ${rel}: palette ${n.palette}, dark: ${n.dark}, hex ${n.hex}, text-[px] ${n.size}`);
  } else legacy.push([rel, n, total]);
}
const sum = (k) => legacy.reduce((s, [, n]) => s + n[k], 0);
console.log(`legacy screens: ${legacy.length} files · palette ${sum("palette")} · dark: ${sum("dark")} · hex ${sum("hex")} · text-[px] ${sum("size")}`);
if (process.argv.includes("--list")) for (const [rel, , t] of legacy.sort((a, b) => b[2] - a[2])) console.log(`  ${String(t).padStart(4)}  ${rel}`);
if (strictErrors) {
  console.error(`${strictErrors} raw colour / size uses in files that must use design tokens`);
  process.exit(1);
}
console.log("design-system files: no raw colours ✓");
