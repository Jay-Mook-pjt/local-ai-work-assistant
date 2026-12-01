"use client";

// Role-based workspace PHASE 5 — the AI panel of a work item. Questions go to the local LLM through the existing chat
// pipeline with this item and its confirmed links as context ([S1] = the item). Facts carry [S#] citations; suggestions and
// drafts are shown apart as "AI 제안". The AI never changes a record.

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Badge, Button, Callout, Panel, Spinner, Textarea } from "@/components/ui";
import { AiAnswer } from "@/components/workspace/AiAnswer";
import { useAnswerEvents } from "@/hooks/useAnswerEvents";
import { useAsync } from "@/hooks/useAsync";
import { AI_PROMPTS } from "@/lib/workDetail";
import { getChatSession } from "@/services/chat";
import { askWorkAi, getWorkAi } from "@/services/work";
import type { WorkKind } from "@/types/workspace";

function Conversation({ sessionId }: { sessionId: string }) {
  const liveRef = useRef(false); // PHASE 3: stage changes arrive over the event stream; polling is the fallback
  const s = useAsync(() => getChatSession(sessionId), [sessionId], {
    pollMs: 1500,
    shouldPoll: (d) => !liveRef.current && !!d?.messages.some((m) => m.status === "PENDING"),
  });
  useAnswerEvents(sessionId, s.data, s.setData, s.reload, liveRef);
  const end = useRef<HTMLDivElement>(null);
  const count = s.data?.messages.length ?? 0;
  const last = s.data?.messages.at(-1)?.status;
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [count, last]);
  if (s.error) return <Callout tone="danger">{s.error.message}</Callout>;
  if (!s.data) return <Spinner className="size-4" />;
  return (
    <div className="space-y-3">
      {s.data.messages.map((m) =>
        m.role === "user" ? (
          <p key={m.id} className="ml-6 rounded-md bg-primary-subtle px-3 py-2 text-small break-words whitespace-pre-wrap text-foreground">
            {m.content}
          </p>
        ) : (
          <div key={m.id} className="rounded-md border border-border px-3 py-2.5">
            <AiAnswer m={m} onChanged={s.reload} />
          </div>
        ),
      )}
      <div ref={end} />
    </div>
  );
}

export function AiPanel({ kind, id }: { kind: WorkKind; id: string }) {
  const info = useAsync(() => getWorkAi(kind, id), [kind, id]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const current = sessionId ?? info.data?.session_id ?? null;

  const send = async (q: string) => {
    if (!q.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await askWorkAi(kind, id, q.trim());
      setSessionId(r.session_id);
      setTick((n) => n + 1);
      setText("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(text);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(text);
    }
  };

  return (
    <Panel
      title="AI 패널"
      meta={<Badge tone="ai">이 업무 기준</Badge>}
      actions={current ? (
        <Link href={`/assistant?session=${current}`} className="text-small font-medium text-primary hover:underline">
          대화 전체
        </Link>
      ) : undefined}
      bodyClassName="space-y-3 p-4"
    >
      {info.error ? (
        <Callout tone="danger">{info.error.message}</Callout>
      ) : !info.data ? (
        <Spinner className="size-4" />
      ) : !info.data.allowed ? (
        <Callout tone="info">이 프로젝트의 자료를 AI 답변에 쓸 권한이 없습니다. 프로젝트 관리자에게 문의하세요.</Callout>
      ) : (
        <>
          <p className="text-small text-muted-foreground">
            이 업무와 연결이 확정된 요구사항·회의·문서·테스트·업무 기록을 근거로 답합니다. 제안·초안은 &lsquo;AI 제안&rsquo;으로 따로 표시합니다.
          </p>
          <div className="flex flex-wrap gap-1.5">
            {AI_PROMPTS.map((p) => (
              <Button key={p.label} variant="secondary" size="sm" disabled={busy} onClick={() => void send(p.question)}>
                {p.label}
              </Button>
            ))}
          </div>
          {current && (
            <div className="max-h-[60vh] overflow-y-auto pr-1">
              <Conversation key={`${current}-${tick}`} sessionId={current} />
            </div>
          )}
          <form onSubmit={submit} className="space-y-2">
            {error && <Callout tone="danger">{error}</Callout>}
            <Textarea
              rows={2}
              maxLength={2000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKey}
              placeholder="이 업무에 대해 질문하세요 (Enter 보내기)"
              aria-label="AI에게 질문"
            />
            <div className="flex items-center justify-between gap-2">
              <p className="text-caption text-muted-foreground">AI는 기록을 바꾸지 않습니다.</p>
              <Button variant="primary" type="submit" size="sm" loading={busy} disabled={!text.trim()}>
                질문
              </Button>
            </div>
          </form>
        </>
      )}
    </Panel>
  );
}
