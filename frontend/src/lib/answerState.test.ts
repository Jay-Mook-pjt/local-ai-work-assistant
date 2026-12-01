import { describe, expect, it } from "vitest";
import { applyAnswerEvent, canRetry, pendingAnswerId, pendingLine } from "./answerState";
import type { ChatMessage } from "@/types/chat";

describe("answer state", () => {
  const t0 = Date.parse("2026-12-01T06:00:00Z");
  it("reads the stage, the queue and the elapsed time", () => {
    expect(pendingLine({ stage: "QUEUED", queue_ahead: 2, started_at: null }, t0)).toBe("대기 중 · 앞에 2건");
    expect(pendingLine({ stage: "QUEUED", queue_ahead: 0, started_at: null }, t0)).toBe("대기 중");
    expect(
      pendingLine(
        {
          stage: "GENERATE",
          queue_ahead: null,
          started_at: "2026-12-01T05:59:48Z",
        },
        t0,
      ),
    ).toBe("답변 작성 중 · 12초");
    expect(
      pendingLine(
        {
          stage: "VERIFY",
          queue_ahead: null,
          started_at: "2026-12-01T05:58:55Z",
        },
        t0,
      ),
    ).toBe("근거 확인 중 · 1분 5초");
    expect(pendingLine({ stage: null, queue_ahead: 1, started_at: null }, t0)).toBe("대기 중 · 앞에 1건"); // older answers have no stage
  });
  it("offers a retry for failed and stopped answers only", () => {
    expect(["PENDING", "DONE", "FAILED", "CANCELLED"].map((status) => canRetry({ status, role: "assistant" } as never))).toEqual([false, false, true, true]);
    expect(canRetry({ status: "FAILED", role: "user" } as never)).toBe(false);
  });

  const msg = (id: string, over: Partial<ChatMessage> = {}) =>
    ({
      id,
      role: "assistant",
      status: "PENDING",
      content: "",
      ...over,
    }) as ChatMessage;
  it("applies the event stream to the conversation", () => {
    const d = {
      title: "t",
      messages: [msg("q", { role: "user", status: "DONE" }), msg("a", { stage: "QUEUED" })],
    };
    const s1 = applyAnswerEvent(d, {
      kind: "stage",
      data: {
        id: "a",
        stage: "GENERATE",
        queue_ahead: 0,
        started_at: "2026-12-01T06:00:00Z",
      },
    });
    expect(s1.messages[1]).toMatchObject({ stage: "GENERATE", queue_ahead: 0 });
    expect(s1.title).toBe("t");
    const s2 = applyAnswerEvent(s1, {
      kind: "partial",
      data: { id: "a", text: "REST는" },
    });
    expect(s2.messages[1].partial).toBe("REST는");
    const done = msg("a", {
      status: "DONE",
      content: "끝",
      general_knowledge: "REST는 자원…",
    });
    const s3 = applyAnswerEvent(s2, {
      kind: "done",
      data: { id: "a", message: done },
    });
    expect(s3.messages[1]).toBe(done);
    expect(s3.messages[1].partial).toBeUndefined(); // the draft goes away with the saved answer
    expect(
      applyAnswerEvent(s3, {
        kind: "partial",
        data: { id: "a", text: "늦은 초안" },
      }),
    ).toBe(s3); // never reopens a finished answer
    expect(applyAnswerEvent(s3, { kind: "done", data: { id: "a", message: null } })).toBe(s3);
    expect(
      applyAnswerEvent(s3, {
        kind: "stage",
        data: {
          id: "zz",
          stage: "VERIFY",
          queue_ahead: null,
          started_at: null,
        },
      }),
    ).toBe(s3);
  });
  it("follows the last pending answer", () => {
    expect(pendingAnswerId([msg("a", { status: "DONE" }), msg("b"), msg("u", { role: "user" })])).toBe("b");
    expect(pendingAnswerId([msg("a", { status: "FAILED" })])).toBeNull();
    expect(pendingAnswerId(undefined)).toBeNull();
  });
});
