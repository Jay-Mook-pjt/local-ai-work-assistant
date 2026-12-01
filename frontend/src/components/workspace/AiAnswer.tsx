"use client";

// Role-based workspace PHASE 5–6 — one AI answer: facts with [S#] citations, the AI's suggestion apart ("AI 제안", code blocks
// shown as text with a copy button), notes and the records used. Shared by the work item AI panel and development support.

import { useState } from "react";
import { CitedText, SourceList } from "@/components/common/Cited";
import { AiSuggestion, Badge, Button, Callout, Spinner, notify } from "@/components/ui";
import { splitCode } from "@/lib/dev";
import type { ChatMessage } from "@/types/chat";

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      notify.success("코드를 복사했습니다.");
    } catch {
      notify.error("복사하지 못했습니다. 직접 선택해 복사하세요.");
    }
  };
  return (
    <div className="my-2 overflow-hidden rounded-sm border border-border bg-surface">
      <div className="flex items-center justify-between border-b border-border px-2 py-1 text-caption text-muted-foreground">
        <span className="font-mono">{lang || "코드"}</span>
        <Button variant="ghost" size="sm" onClick={() => void copy()}>
          복사
        </Button>
      </div>
      <pre className="max-h-[28rem] overflow-auto p-2 font-mono text-small leading-relaxed">
        <code>{text}</code>
      </pre>
    </div>
  );
}

export function SuggestionText({ text }: { text: string }) {
  return (
    <div className="min-w-0">
      {splitCode(text).map((s, i) =>
        s.kind === "code" ? <CodeBlock key={i} lang={s.lang} text={s.text} /> : <p key={i} className="break-words whitespace-pre-wrap">{s.text.trim()}</p>,
      )}
    </div>
  );
}

export function AiAnswer({ m, pendingText = "기록을 찾고 답변을 만드는 중입니다… (이 Mac의 로컬 AI)" }: { m: ChatMessage; pendingText?: string }) {
  const [focus, setFocus] = useState<string | null>(null);
  if (m.status === "PENDING")
    return (
      <p className="flex items-center gap-2 text-small text-muted-foreground">
        <Spinner className="size-4" /> {pendingText}
      </p>
    );
  if (m.status === "FAILED") return <Callout tone="danger" title="답변을 만들지 못했습니다.">{m.content}</Callout>;
  const showRef = (ref: string) => {
    setFocus(ref);
    requestAnimationFrame(() => document.getElementById(`src-${ref}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  };
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex flex-wrap gap-1.5">
        {m.mode === "AI" && <Badge tone="primary">기록 기반 답변</Badge>}
        {m.mode === "RECORDS" && <Badge tone="neutral">찾은 기록만 표시 · AI 없음</Badge>}
        {m.mode === "RULE" && <Badge tone="neutral">안내</Badge>}
        {m.insufficient && <Badge tone="warning">근거 부족</Badge>}
      </div>
      <CitedText text={m.content} onRef={showRef} />
      {m.general_knowledge && (
        <AiSuggestion title="AI 제안 · 기록 아님 · 검토 후 사용" className="mt-2">
          <SuggestionText text={m.general_knowledge} />
        </AiSuggestion>
      )}
      {!!m.notes?.length && (
        <ul className="mt-2 space-y-1">
          {m.notes.map((n, i) => (
            <li key={i} className="rounded-xs bg-warning-subtle px-2 py-1 text-caption text-warning-text">
              {n}
            </li>
          ))}
        </ul>
      )}
      {!!m.sources?.length && <SourceList sources={m.sources} content={m.content} focus={focus} />}
      {m.mode === "AI" && m.llm_model && (
        <p className="mt-1.5 text-caption text-muted-foreground">
          로컬 모델 {m.llm_model}
          {m.seconds != null && ` · ${m.seconds}초`}
        </p>
      )}
    </div>
  );
}
