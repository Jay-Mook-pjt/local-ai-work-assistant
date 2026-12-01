"use client";

// Role-based workspace PHASE 5–6 — one AI answer: facts with [S#] citations, the AI's suggestion apart ("AI 제안", code blocks
// shown as text with a copy button), notes and the records used. Shared by the work item AI panel and development support.

import { useEffect, useState } from "react";
import { CitedText, SourceList } from "@/components/common/Cited";
import { AiSuggestion, Badge, Button, Callout, Spinner, notify } from "@/components/ui";
import { STAGES, STAGE_LABEL, canRetry, pendingLine } from "@/lib/answerState";
import { contextLine } from "@/lib/chat";
import { splitCode } from "@/lib/dev";
import { cancelAnswer, retryAnswer } from "@/services/chat";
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

function useNow(active: boolean): number {
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!active) return;
    const tick = () => setNow(Date.now());
    tick();
    const t = window.setInterval(tick, 1000);
    return () => window.clearInterval(t);
  }, [active]);
  return now;
}

/** PHASE 2: an answer in progress — stage, queue position, elapsed time, and 중지. */
export function PendingAnswer({ m, onChanged, hint }: { m: ChatMessage; onChanged?: () => void; hint?: string }) {
  const now = useNow(true);
  const [busy, setBusy] = useState(false);
  const stop = async () => {
    setBusy(true);
    try {
      await cancelAnswer(m.id);
      onChanged?.();
    } catch (e) {
      notify.error("중지하지 못했습니다.", e instanceof Error ? e.message : undefined);
    } finally {
      setBusy(false);
    }
  };
  const at = STAGES.indexOf(m.stage as (typeof STAGES)[number]);
  return (
    <div className="space-y-1.5">
      {/* only the stage is announced — not every second of the timer, not every word of the draft */}
      <span className="sr-only" aria-live="polite">
        {STAGE_LABEL[m.stage ?? "QUEUED"]}
      </span>
      <div className="flex flex-wrap items-center gap-2 text-small text-muted-foreground">
        <Spinner className="size-4" />
        <span>{now ? pendingLine(m, now) : STAGE_LABEL[m.stage ?? "QUEUED"]}</span>
        {onChanged && (
          <Button variant="secondary" size="sm" className="ml-auto" loading={busy} onClick={() => void stop()}>
            중지
          </Button>
        )}
      </div>
      <ol className="flex flex-wrap gap-1.5 text-caption" aria-label="진행 단계">
        {STAGES.map((st, i) => (
          <li key={st} className={i < at ? "text-success-text" : i === at ? "font-medium text-foreground" : "text-muted-foreground"}>
            {i > 0 && <span className="mr-1.5 text-muted-foreground">›</span>}
            {STAGE_LABEL[st]}
            {i < at && " ✓"}
          </li>
        ))}
      </ol>
      {m.partial ? <DraftText text={m.partial} /> : hint && <p className="text-caption text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** PHASE 3: the general explanation while the model writes it. Not checked yet and not saved: the finished answer replaces it. */
export function DraftText({ text }: { text: string }) {
  return (
    <div className="rounded-lg border border-dashed border-border-strong bg-surface-muted px-3 py-2 text-small">
      <p className="mb-1 text-caption font-medium text-muted-foreground">작성 중 · 확정 전 — 일반 지식 초안입니다. 완료되면 확인된 답변으로 바뀝니다.</p>
      <p className="break-words whitespace-pre-wrap">
        {text}
        <span className="ml-0.5 inline-block h-[1em] w-1.5 animate-pulse bg-foreground-secondary align-text-bottom motion-reduce:animate-none" aria-hidden />
      </p>
    </div>
  );
}

/** PHASE 2: a failed or stopped answer, with 다시 시도 (same question, permissions checked again). */
export function EndedAnswer({ m, onChanged }: { m: ChatMessage; onChanged?: () => void }) {
  const [busy, setBusy] = useState(false);
  const again = async () => {
    setBusy(true);
    try {
      await retryAnswer(m.id);
      onChanged?.();
    } catch (e) {
      notify.error("다시 시도하지 못했습니다.", e instanceof Error ? e.message : undefined);
    } finally {
      setBusy(false);
    }
  };
  const action = onChanged && canRetry(m) && (
    <Button variant="secondary" size="sm" loading={busy} onClick={() => void again()}>
      다시 시도
    </Button>
  );
  if (m.status === "CANCELLED")
    return (
      <div className="flex flex-wrap items-center gap-2 text-small text-muted-foreground">
        <span>{m.content || "중지했습니다."}</span>
        {action}
      </div>
    );
  return (
    <Callout tone="danger" title="답변을 만들지 못했습니다.">
      <p>{m.content}</p>
      {action && <div className="mt-2">{action}</div>}
    </Callout>
  );
}

/** An answer made from records of a project the user can no longer see (backend withholds its content). */
export function WithheldAnswer({ reason }: { reason: string }) {
  return (
    <Callout tone="warning" title="권한이 바뀌어 이 답변을 표시하지 않습니다">
      {reason} 이 답변은 이후 질문의 문맥에도 쓰지 않습니다.
    </Callout>
  );
}

/** An answer stored before its sources were recorded. */
export function ProvenanceUnknown() {
  return (
    <Badge tone="warning" title="예전에 저장된 답변이라 어떤 기록에서 나왔는지 알 수 없습니다. 이후 질문의 문맥에는 쓰지 않습니다.">
      출처 정보 없음
    </Badge>
  );
}

export function AiAnswer({ m, pendingText, onChanged }: { m: ChatMessage; pendingText?: string; onChanged?: () => void }) {
  const [focus, setFocus] = useState<string | null>(null);
  if (m.status === "PENDING") return <PendingAnswer m={m} onChanged={onChanged} hint={pendingText} />;
  if (m.status === "FAILED" || m.status === "CANCELLED") return <EndedAnswer m={m} onChanged={onChanged} />;
  if (m.withheld_reason) return <WithheldAnswer reason={m.withheld_reason} />;
  const showRef = (ref: string) => {
    setFocus(ref);
    requestAnimationFrame(() => document.getElementById(`src-${ref}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  };
  const usedContext = contextLine(m.scope?.context);
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex flex-wrap gap-1.5">
        {m.mode === "AI" && <Badge tone="primary">기록 기반 답변</Badge>}
        {m.mode === "RECORDS" && <Badge tone="neutral">찾은 기록만 표시 · AI 없음</Badge>}
        {m.mode === "RULE" && <Badge tone="neutral">안내</Badge>}
        {m.insufficient && <Badge tone="warning">근거 부족</Badge>}
        {m.provenance_unknown && <ProvenanceUnknown />}
      </div>
      {usedContext && <p className="mb-1 text-caption text-muted-foreground">{usedContext}</p>}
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
