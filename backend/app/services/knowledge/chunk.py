"""Blocks → search chunks of a few paragraphs.

A chunk never crosses a page, slide, sheet or section, so its location stays exact for the
evidence link. Long paragraphs are split at sentence ends.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.knowledge.extract import Block

TARGET_CHARS = 600
MAX_CHARS = 1000
GROUP_KEYS = ("page", "slide", "sheet", "section")
_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+|(?<=다\.)\s*|(?<=요\.)\s*")


@dataclass
class Chunk:
    position: int
    text: str
    location: dict


def _group(loc: dict) -> tuple:
    for k in GROUP_KEYS:
        if k in loc:
            return (k, loc[k])
    return ("", None)


def split_long(text: str, limit: int = MAX_CHARS) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, buf = [], ""
    for s in (x for x in _SENTENCE_END.split(text) if x and x.strip()):
        while len(s) > limit:  # no sentence end at all: hard cut
            if buf:
                parts.append(buf)
                buf = ""
            parts.append(s[:limit])
            s = s[limit:]
        if buf and len(buf) + 1 + len(s) > limit:
            parts.append(buf)
            buf = s
        else:
            buf = f"{buf} {s}".strip()
    if buf:
        parts.append(buf)
    return parts


def _location(blocks: list[Block]) -> dict:
    first, last = blocks[0].location, blocks[-1].location
    key, value = _group(first)
    loc: dict = {key: value} if key else {}
    if key == "section" and value is None:
        loc = {}
    for detail in ("row", "paragraph", "line"):
        if detail in first:
            a, b = first[detail], last.get(detail, first[detail])
            loc[detail] = a if a == b else f"{a}-{b}"
    if any(b.location.get("notes") for b in blocks):
        loc["notes"] = True
    return loc


def chunk(blocks: list[Block], target: int = TARGET_CHARS) -> list[Chunk]:
    out: list[Chunk] = []
    cur: list[Block] = []
    size = 0

    def flush() -> None:
        nonlocal cur, size
        if cur:
            out.append(Chunk(len(out), "\n".join(b.text for b in cur), _location(cur)))
        cur, size = [], 0

    for b in blocks:
        pieces = split_long(b.text)
        for piece in pieces:
            pb = Block(piece, b.location, b.kind)
            if cur and (_group(cur[-1].location) != _group(pb.location) or size + len(piece) > target):
                flush()
            cur.append(pb)
            size += len(piece)
    flush()
    return out
