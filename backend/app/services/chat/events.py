"""Conversational assistant PHASE 3: what the screen hears while an answer is made (Server-Sent Events).

GET /api/chat/sessions/{id}/events sends, for the conversation's answer in progress:
  hello   — connected
  stage   — {id, stage, queue_ahead, started_at} whenever it changes (QUEUED · SEARCH · GENERATE · VERIFY)
  partial — {id, text}: the general-knowledge explanation of a general question while the model writes it (a draft:
            shown apart and replaced by the saved answer; never sent for an answer built from project records)
  done    — {message}: the finished answer exactly as the session view shows it (same permission filter)
  idle    — nothing is being answered (the stream ends)
  timeout — the stream ran out of time; the screen falls back to polling
plus a comment line every 15 s so proxies keep the connection open. Polling GET /sessions/{id} stays the compatible path.

Each check opens a short database session (a long answer must not hold a connection for minutes). The stream wakes when
the answer changes (store.wait_change) and at least once a second; a status change made by another process (a restart) is
seen within that second.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from typing import Any

from app.models import ChatMessage, ChatSession

_ESC = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
HEARTBEAT_SECONDS = 15.0
# some browsers (Safari) hold back the first ~1 KB of a stream: a comment of padding lets the first event through at once
PADDING = ":" + " " * 2048 + "\n\n"


def partial_field(raw: str, field: str) -> str | None:
    """The value of the string `field` in JSON text that may still be cut off mid-way (an object the model is writing).
    None until the field's value has started. An escape sequence cut off at the end is left out until it is complete."""
    m = re.search(r'"' + re.escape(field) + r'"\s*:\s*"', raw)
    if m is None:
        return None
    out: list[str] = []
    i, n = m.end(), len(raw)
    while i < n:
        c = raw[i]
        if c == '"':
            break
        if c != "\\":
            out.append(c)
            i += 1
            continue
        if i + 1 >= n:
            break
        e = raw[i + 1]
        if e == "u":
            hexa = raw[i + 2:i + 6]
            if len(hexa) < 4 or not re.fullmatch(r"[0-9a-fA-F]{4}", hexa):
                break
            out.append(chr(int(hexa, 16)))
            i += 6
            continue
        out.append(_ESC.get(e, e))
        i += 2
    text = "".join(out)
    try:  # join surrogate pairs (😀); drop a half pair at the end
        text = text.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:
        text = text[:-1].encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return text


COALESCE_SECONDS = 0.1  # several words of a draft go out as one event


def _wait_for_change(timeout: float) -> None:
    from app.services.chat import store  # noqa: PLC0415

    store.wait_change(timeout)
    time.sleep(COALESCE_SECONDS)


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def stream(
    session_factory,
    session_id: str,
    user_id: str,
    *,
    present: Callable[[Any, ChatSession], list[dict]],
    sleep: Callable[[float], None] | None = None,
    poll: float = 1.0,
    max_seconds: float = 960,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[str]:
    """Events for the answer in progress in one conversation, until it ends. `present(db, session)` gives the messages as
    the user may see them now (api/chat.py); the session's owner is checked again on every round."""
    from app.services.chat import store  # noqa: PLC0415 — store imports this module

    if sleep is None:
        sleep = _wait_for_change
    yield PADDING
    yield sse("hello", {"session_id": session_id})
    start = last_beat = clock()
    tracked: str | None = None
    last_stage: tuple | None = None
    last_text: str | None = None
    while True:
        with session_factory() as db:
            s = db.get(ChatSession, session_id)
            if s is None or s.user_id != user_id:  # deleted meanwhile
                yield sse("idle", {})
                return
            if tracked is None:
                tracked = store.latest_pending_id(db, session_id)
                if tracked is None:
                    yield sse("idle", {})
                    return
            store.recover_orphans(db, session_id)  # an answer nobody works on ends here too (FAILED)
            m = db.get(ChatMessage, tracked)
            if m is not None:
                db.refresh(m)
            if m is None or m.status != "PENDING":
                found = next((x for x in present(db, s) if x.get("id") == tracked), None)
                yield sse("done", {"id": tracked, "message": found})
                return
            stage = (m.stage, store.queue_ahead(db, m), m.started_at)
        if stage != last_stage:
            last_stage = stage
            yield sse("stage", {"id": tracked, "stage": stage[0], "queue_ahead": stage[1], "started_at": stage[2]})
        text = store.partial(tracked)
        if text and text != last_text:
            last_text = text
            yield sse("partial", {"id": tracked, "text": text})
        now = clock()
        if now - start > max_seconds:
            yield sse("timeout", {"id": tracked})
            return
        if now - last_beat >= HEARTBEAT_SECONDS:
            last_beat = now
            yield ": ping\n\n"
        sleep(poll)
