// Conversational assistant PHASE 2: how an answer's state reads on screen (shared by the assistant, the work AI panel and
// development support).
import type { AnswerStage, ChatMessage } from "@/types/chat";

export const STAGE_LABEL: Record<AnswerStage, string> = {
  QUEUED: "대기 중",
  SEARCH: "자료 찾는 중",
  GENERATE: "답변 작성 중",
  VERIFY: "근거 확인 중",
};
export const STAGES: AnswerStage[] = ["SEARCH", "GENERATE", "VERIFY"];

/** One line for a PENDING answer: the stage, how many wait before it, and the time since work started. */
export function pendingLine(m: Pick<ChatMessage, "stage" | "queue_ahead" | "started_at">, now: number): string {
  const stage = m.stage ?? "QUEUED";
  const parts = [STAGE_LABEL[stage]];
  if (stage === "QUEUED" && m.queue_ahead) parts.push(`앞에 ${m.queue_ahead}건`);
  if (m.started_at) {
    const s = Math.max(0, Math.round((now - Date.parse(m.started_at)) / 1000));
    parts.push(s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`);
  }
  return parts.join(" · ");
}

/** Failed or stopped answers can be made again. */
export const canRetry = (m: Pick<ChatMessage, "status" | "role">) => m.role === "assistant" && (m.status === "FAILED" || m.status === "CANCELLED");

// ---- PHASE 3: what the event stream (GET /api/chat/sessions/{id}/events) changes on screen -----------------------------------

export type AnswerEvent =
  | {
      kind: "stage";
      data: {
        id: string;
        stage: AnswerStage | null;
        queue_ahead: number | null;
        started_at: string | null;
      };
    }
  | { kind: "partial"; data: { id: string; text: string } }
  | { kind: "done"; data: { id: string; message: ChatMessage | null } };

/** The conversation after one event. A `done` without a message (not visible any more) changes nothing — the caller reloads. */
export function applyAnswerEvent<T extends { messages: ChatMessage[] }>(detail: T, ev: AnswerEvent): T {
  const i = detail.messages.findIndex((m) => m.id === ev.data.id);
  if (i < 0) return detail;
  const cur = detail.messages[i];
  let next: ChatMessage;
  if (ev.kind === "done") {
    if (!ev.data.message) return detail;
    next = ev.data.message;
  } else if (cur.status !== "PENDING") {
    return detail; // a late stage / draft never reopens a finished answer
  } else if (ev.kind === "stage") {
    next = {
      ...cur,
      stage: ev.data.stage,
      queue_ahead: ev.data.queue_ahead,
      started_at: ev.data.started_at,
    };
  } else {
    next = { ...cur, partial: ev.data.text };
  }
  const messages = detail.messages.slice();
  messages[i] = next;
  return { ...detail, messages };
}

/** The answer the event stream should follow: the conversation's last PENDING answer. */
export const pendingAnswerId = (messages: ChatMessage[] | undefined) => messages?.findLast((m) => m.role === "assistant" && m.status === "PENDING")?.id ?? null;
