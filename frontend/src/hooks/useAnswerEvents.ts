"use client";

// Conversational assistant PHASE 3 — follows the conversation's answer in progress over Server-Sent Events
// (GET /api/chat/sessions/{id}/events): stage changes and the draft of a general explanation arrive as they happen, the
// finished answer replaces it. Polling (useAsync) is the fallback: it pauses while the stream is open and takes over when
// the stream ends, fails, or the browser has no EventSource.

import { useEffect, useRef, type RefObject } from "react";
import { applyAnswerEvent, pendingAnswerId, type AnswerEvent } from "@/lib/answerState";
import type { ChatMessage } from "@/types/chat";

export function useAnswerEvents<T extends { messages: ChatMessage[] }>(
  sessionId: string | null,
  data: T | undefined,
  setData: (v: T) => void,
  reload: () => void,
  liveRef: RefObject<boolean>,
): void {
  const latest = useRef(data);
  const fns = useRef({ setData, reload });
  useEffect(() => {
    latest.current = data;
    fns.current = { setData, reload };
  });
  const pending = pendingAnswerId(data?.messages);

  useEffect(() => {
    if (!sessionId || !pending || typeof EventSource === "undefined") return;
    const es = new EventSource(`/api/chat/sessions/${encodeURIComponent(sessionId)}/events`);
    liveRef.current = true;
    let ended = false;
    const end = () => {
      if (ended) return;
      ended = true;
      es.close();
      liveRef.current = false;
      fns.current.reload(); // the saved state (and polling again if it is somehow still pending)
    };
    const on = (kind: AnswerEvent["kind"]) => (e: MessageEvent<string>) => {
      try {
        const ev = { kind, data: JSON.parse(e.data) } as AnswerEvent;
        if (latest.current) {
          const next = applyAnswerEvent(latest.current, ev);
          latest.current = next;
          fns.current.setData(next);
        }
      } catch {
        /* a malformed event is ignored; polling still brings the answer */
      }
      if (kind === "done") end();
    };
    es.addEventListener("stage", on("stage"));
    es.addEventListener("partial", on("partial"));
    es.addEventListener("done", on("done"));
    es.addEventListener("idle", end);
    es.addEventListener("timeout", end);
    es.onerror = end; // a dropped connection: back to polling rather than EventSource's own reconnect loop
    return () => {
      ended = true;
      es.close();
      liveRef.current = false;
    };
  }, [sessionId, pending, liveRef]);
}
