"""Checks an LLM answer against the records it was given.

* [S#] that does not exist is removed (the model cannot invent a source).
* A sentence-length line without any [S#] is kept but marked "(근거 없음)" — shown, not hidden,
  so the user sees which parts are not backed by a record.
* Dates in the answer must appear in a record; otherwise they are listed as unverified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

REF = re.compile(r"\[S(\d+)\]")
_GROUP = re.compile(r"\[\s*(S\d+(?:\s*[,，/]\s*S?\d+)+)\s*\]")
_RANGE = re.compile(r"\[\s*S(\d+)\s*[~\-–]\s*S?(\d+)\s*\]")  # [S4~S7] / [S4-7]
UNBACKED = " (근거 없음)"
MIN_CLAIM_CHARS = 14

_ISO = re.compile(r"(?<!\d)(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?!\d)")
_KO = re.compile(r"(?<!\d)(?:(20\d{2})\s*년\s*)?(1[0-2]|0?[1-9])\s*월\s*(3[01]|[12]\d|0?[1-9])\s*일")


@dataclass
class Checked:
    text: str
    used: list[str] = field(default_factory=list)  # refs that remain, in order of first use
    notes: list[str] = field(default_factory=list)
    unbacked_lines: int = 0


def _expand_groups(text: str) -> str:
    def repl(m: re.Match) -> str:
        nums = re.findall(r"\d+", m.group(1))
        return "".join(f"[S{n}]" for n in nums)

    def rng(m: re.Match) -> str:
        a, b = int(m.group(1)), int(m.group(2))
        return "".join(f"[S{n}]" for n in range(a, b + 1)) if a <= b and b - a < 30 else m.group(0)

    return _GROUP.sub(repl, _RANGE.sub(rng, text))


def dates_in(text: str) -> set[tuple[int | None, int, int]]:
    out: set[tuple[int | None, int, int]] = set()
    for y, m, d in _ISO.findall(text or ""):
        out.add((int(y), int(m), int(d)))
    for y, m, d in _KO.findall(text or ""):
        out.add((int(y) if y else None, int(m), int(d)))
    return out


def _known(date_: tuple[int | None, int, int], pool: set[tuple[int | None, int, int]]) -> bool:
    y, m, d = date_
    return any(m == pm and d == pd and (y is None or py is None or y == py) for py, pm, pd in pool)


# "기록에 없습니다" is not a claim about the work — it needs no source.
_NOT_FOUND = re.compile(r"확인할\s*수\s*없|확인되지\s*않|기록에\s*없|기록이\s*없|찾지\s*못|확인\s*불가|나와\s*있지\s*않|"
                        r"(해당|관련)\s.{0,24}없(음|습니다)\.?$|기록\s*없음")


def _is_claim(line: str) -> bool:
    body = re.sub(r"^\s*([-*•·]|\d+[.)])\s*", "", line).strip()
    if _NOT_FOUND.search(body) and not REF.search(body):
        return False
    if len(body) < MIN_CLAIM_CHARS or body.startswith("#") or body.endswith((":", "：")):
        return False
    if re.fullmatch(r"\*\*[^*]+\*\*:?", body):  # bold heading
        return False
    bullet = bool(re.match(r"^\s*([-*•·]|\d+[.)])\s", line))
    if not bullet and len(body) <= 40 and not re.search(r"(다|요|음|함|됨|임|니다)[.!]?$", body):  # "프로젝트: BANCA" style header
        return False
    return True


def check(answer: str, refs: set[str], source_texts: dict[str, str]) -> Checked:
    text = _expand_groups(answer or "").strip()
    bad = sorted({f"S{n}" for n in REF.findall(text)} - refs, key=lambda r: int(r[1:]))
    out = Checked(text="")
    if bad:
        text = REF.sub(lambda m: "" if f"S{m.group(1)}" in bad else m.group(0), text)
        out.notes.append(f"기록에 없는 출처 번호({', '.join(bad)})를 답변에서 지웠습니다.")
    lines = []
    for line in text.splitlines():
        if line.strip() and _is_claim(line) and not REF.search(line):
            line = line.rstrip() + UNBACKED
            out.unbacked_lines += 1
        lines.append(line)
    out.text = "\n".join(lines).strip()
    if out.unbacked_lines:
        out.notes.append(f"출처가 표시되지 않은 문장 {out.unbacked_lines}개가 있습니다(‘근거 없음’ 표시). 기록과 대조해 확인하세요.")
    for r in REF.findall(out.text):
        if f"S{r}" not in out.used:
            out.used.append(f"S{r}")
    pool: set[tuple[int | None, int, int]] = set()
    for t in source_texts.values():
        pool |= dates_in(t)
    unknown = sorted({f"{m}월 {d}일" if y is None else f"{y}-{m:02d}-{d:02d}" for (y, m, d) in dates_in(out.text) if not _known((y, m, d), pool)})
    if unknown:
        out.notes.append(f"기록에서 확인되지 않은 날짜: {', '.join(unknown)}")
    return out
