"""Codemod (PHASE 5–7): Tailwind palette classes → design tokens (DESIGN.md §2), dark: colour variants dropped
(tokens switch with the theme). Works on whole class tokens inside the source; prints a per-file count.
usage: tokenize.py [--dry] file..."""
from __future__ import annotations

import re, sys

STATUS = {"red": "danger", "rose": "danger", "emerald": "success", "green": "success", "amber": "warning", "orange": "warning", "yellow": "warning",
          "sky": "info", "blue": "info", "violet": "ai", "purple": "ai"}
COLOR = r"(slate|gray|zinc|neutral|indigo|red|rose|emerald|green|amber|orange|yellow|sky|blue|violet|purple)"
TOKEN = re.compile(r"(?<![\w:/\[-])((?:[a-z-]+:)*)(bg|text|border|ring|divide|outline|from|to|fill|stroke|placeholder|decoration)-" + COLOR + r"-(\d{2,3})(/\d+)?(?![\w-])")
DARK = re.compile(r"(?<![\w-])dark:(?:[a-z-]+:)*(?:bg|text|border|ring|divide|outline|from|to|placeholder|decoration)-[\w\[\]#/.-]+")
DARK_WHITE = re.compile(r"(?<![\w-])dark:(?:[a-z-]+:)*(?:bg|text|border)-(?:white|black)(?:/\d+)?(?![\w-])")


def map_one(prop: str, color: str, shade: int, alpha: str | None) -> str | None:
    a = alpha or ""
    if color in ("slate", "gray", "zinc", "neutral"):
        if prop == "text":
            return "text-foreground" if shade >= 800 else "text-foreground-secondary" if shade >= 600 else "text-muted-foreground" if shade >= 400 else "text-border-strong"
        if prop == "placeholder":
            return "placeholder-muted-foreground"
        if prop == "bg":
            return ("bg-surface-muted" if shade <= 300 else "bg-neutral") + a if shade < 700 else "bg-foreground" + a
        if prop in ("border", "divide", "outline"):
            return f"{prop}-border" if shade <= 200 else f"{prop}-border-strong"
        if prop == "ring":
            return "ring-border-strong"
        return None
    if color == "indigo":
        if prop == "text":
            return "text-primary"
        if prop == "bg":
            return ("bg-primary-subtle" if shade <= 200 else "bg-primary") + a
        if prop in ("border", "outline", "divide"):
            return f"{prop}-primary" + (a or ("/40" if shade <= 300 else ""))
        if prop == "ring":
            return "ring-primary" + a
        return None
    st = STATUS.get(color)
    if not st:
        return None
    if prop == "text":
        return f"text-{st}-text"
    if prop == "bg":
        return (f"bg-{st}-subtle" if shade <= 200 else f"bg-{st}") + a
    if prop in ("border", "outline", "divide"):
        return f"{prop}-{st}" + (a or ("/30" if shade <= 300 else ""))
    if prop == "ring":
        return f"ring-{st}" + a
    return None


def convert(src: str) -> tuple[str, int]:
    n = 0

    def sub(m):
        nonlocal n
        variants, prop, color, shade, alpha = m.group(1), m.group(2), m.group(3), int(m.group(4)), m.group(5)
        if variants.startswith("dark:"):
            return m.group(0)  # handled below
        r = map_one(prop, color, shade, alpha)
        if r is None:
            return m.group(0)
        n += 1
        if variants == "hover:" and r == "bg-primary":
            return "hover:bg-primary-hover"
        return variants + r

    out = TOKEN.sub(sub, src)
    # dark: colour variants are no longer needed — the tokens change with the theme
    d = len(DARK.findall(out)) + len(DARK_WHITE.findall(out))
    out = re.sub(r" ?" + DARK.pattern, "", out)
    out = re.sub(r" ?" + DARK_WHITE.pattern, "", out)
    # solid fills keep readable text
    out = re.sub(r"\bbg-primary(\s+(?:[\w:-]+\s+)*?)text-white\b", r"bg-primary\1text-primary-foreground", out)
    out = re.sub(r"\btext-white(\s+(?:[\w:-]+\s+)*?)bg-primary\b(?![-/])", r"text-primary-foreground\1bg-primary", out)
    out = re.sub(r"\bbg-danger(\s+(?:[\w:-]+\s+)*?)text-white\b", r"bg-danger\1text-danger-foreground", out)
    out = re.sub(r"(?<![\w:-])bg-white(?![\w/-])", "bg-surface", out)
    return out, n


if __name__ == "__main__":
    dry = "--dry" in sys.argv
    total = 0
    for path in [a for a in sys.argv[1:] if a != "--dry"]:
        src = open(path, encoding="utf-8").read()
        out, n = convert(src)
        total += n
        print(f"{n:5d}  {path}")
        if not dry and out != src:
            open(path, "w", encoding="utf-8").write(out)
    print(f"{total:5d}  total")
