import { describe, expect, it } from "vitest";
import { orderSources, parseLine, sourceHref } from "./chat";
import type { ChatSource } from "@/types/chat";

describe("parseLine", () => {
  it("splits citations, bold and the unbacked marker", () => {
    expect(parseLine("**BANCA** 재검증 진행 중 [S1][S3] (근거 없음)")).toEqual([
      { kind: "bold", text: "BANCA" },
      { kind: "text", text: " 재검증 진행 중 " },
      { kind: "ref", ref: "S1" },
      { kind: "ref", ref: "S3" },
      { kind: "text", text: " " },
      { kind: "unbacked", text: "(근거 없음)" },
    ]);
  });
  it("keeps markup-looking text as plain text", () => {
    expect(parseLine("<img src=x onerror=alert(1)> [S2]")).toEqual([
      { kind: "text", text: "<img src=x onerror=alert(1)> " },
      { kind: "ref", ref: "S2" },
    ]);
  });
});

describe("sourceHref", () => {
  it("links each record kind", () => {
    expect(sourceHref({ type: "meeting", meeting_id: "m1", ts: "00:01:30" })).toBe("/meetings/m1?ts=00:01:30");
    expect(sourceHref({ type: "meeting", meeting_id: "m1", ts: "미확인" })).toBe("/meetings/m1");
    expect(sourceHref({ type: "task", task_id: "t", meeting_id: "m2" })).toBe("/meetings/m2");
    expect(sourceHref({ type: "document", document_id: "d", chunk_id: "c" })).toBe("/documents?doc=d&chunk=c");
    expect(sourceHref({ type: "project", project_id: "p" })).toBe("/projects/p");
    expect(sourceHref({ type: "work", kind: "WBS", id: "w1" })).toBe("/me/tasks/WBS/w1");
    expect(sourceHref({ type: "work", kind: "NOPE" as "WBS", id: "w1" })).toBeNull();
    expect(sourceHref({})).toBeNull();
  });
});

describe("orderSources", () => {
  it("puts cited records first in citation order", () => {
    const s = (ref: string) => ({ ref }) as ChatSource;
    expect(orderSources([s("S1"), s("S2"), s("S3"), s("S4")], "a [S3] b [S1]").map((x) => x.ref)).toEqual(["S3", "S1", "S2", "S4"]);
  });
});

describe("conversation kinds (PHASE 3)", () => {
  it("keeps the assistant, work AI panel and development support conversations apart", async () => {
    const { sessionKind, sessionsOfKind } = await import("./chat");
    const list = [{ context_type: null }, { context_type: "TASK" as const }, { context_type: "DEFECT" as const }, { context_type: "DEV" as const }, {}];
    expect(list.map(sessionKind)).toEqual(["GENERAL", "WORK", "WORK", "DEV", "GENERAL"]);
    expect(sessionsOfKind(list, "ALL")).toHaveLength(5);
    expect(sessionsOfKind(list, "WORK")).toHaveLength(2);
    expect(sessionsOfKind(list, "DEV")).toEqual([{ context_type: "DEV" }]);
  });
});

describe("conversation context line (PHASE 4)", () => {
  it("says what the answer took from the conversation", async () => {
    const { contextLine } = await import("./chat");
    expect(contextLine(undefined)).toBeNull();
    expect(contextLine({ recent: 0, earlier: 0, excluded: 0, follow_up: false, topic_from_before: null })).toBeNull();
    expect(contextLine({ recent: 2, earlier: 0, excluded: 0, follow_up: false, topic_from_before: null })).toBe("이전 대화 2턴 참고");
    expect(contextLine({ recent: 4, earlier: 3, excluded: 1, follow_up: true, topic_from_before: "checkmate 오류" })).toBe(
      "이전 대화 7턴 참고 (최근 4턴 전체 · 3턴 요지) · 1턴 제외(권한·범위) · 이어서 찾은 주제: checkmate 오류",
    );
    expect(contextLine({ recent: 0, earlier: 0, excluded: 2, follow_up: false, topic_from_before: null })).toBe("2턴 제외(권한·범위)");
  });
});
