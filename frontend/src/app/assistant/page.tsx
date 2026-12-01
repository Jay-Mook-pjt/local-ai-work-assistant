"use client";

import { useSearchParams } from "next/navigation";
import { MessageSquareText } from "lucide-react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { EmptyState } from "@/components/ui";
import { Suspense, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Icon } from "@/components/common/Icon";
import { Alert, Badge, Button, ConfirmDialog, Loading, PageHeader, Spinner, cx } from "@/components/common/ui";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { CitedText as AnswerText, SourceList as Sources } from "@/components/common/Cited";
import { EXAMPLE_QUESTIONS } from "@/lib/chat";
import { formatDateTime } from "@/lib/format";
import { askQuestion, createChatSession, deleteChatSession, getChatSession, listChatSessions } from "@/services/chat";
import type { ChatMessage, ChatSession } from "@/types/chat";

const ID = /^[0-9a-f]{32}$/;

function Answer({ m }: { m: ChatMessage }) {
  const [focus, setFocus] = useState<string | null>(null);
  const showRef = (ref: string) => {
    setFocus(ref);
    requestAnimationFrame(() => document.getElementById(`src-${ref}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  };
  if (m.status === "PENDING")
    return (
      <div className="muted flex items-center gap-2 text-sm">
        <Spinner className="h-4 w-4" /> 기록을 찾고 답변을 만드는 중입니다… (이 Mac의 로컬 AI, 보통 수 초~1분)
      </div>
    );
  if (m.status === "FAILED") return <Alert title="답변을 만들지 못했습니다.">{m.content}</Alert>;
  const projects = m.scope?.projects ?? [];
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center gap-1.5 text-xs">
        {m.mode === "AI" && (m.intent === "GENERAL" && !m.sources?.some((s) => s.cited) ? (
          <Badge className="bg-surface-muted text-foreground-secondary">일반 질문 · 업무 기록 없음</Badge>
        ) : (
          <Badge className="bg-primary-subtle text-primary">업무 기록 기반 AI 답변</Badge>
        ))}
        {m.mode === "RECORDS" && <Badge className="bg-surface-muted text-foreground-secondary">찾은 기록만 표시</Badge>}
        {m.mode === "RULE" && <Badge className="bg-surface-muted text-foreground-secondary">안내</Badge>}
        {m.insufficient && <Badge className="bg-warning-subtle text-warning-text">근거 부족</Badge>}
        {projects.length > 0 && (
          <span className="muted">
            범위: {m.scope?.how === "ALL" ? `전체 프로젝트 (${projects.length})` : projects.map((p) => p.name).join(", ")}
            {m.scope?.period && m.scope.period.label !== "기간 지정 없음" && ` · ${m.scope.period.label}`}
            {m.scope?.period?.last_meeting && " · 최근 회의"}
          </span>
        )}
      </div>
      <AnswerText text={m.content} onRef={showRef} />
      {m.general_knowledge && (
        <div className="mt-3 rounded-lg border border-dashed border-border-strong bg-surface-muted px-3 py-2 text-sm">
          <p className="muted mb-1 text-xs font-medium">일반 지식 — 사용자 업무 기록이 아닌 AI 모델의 일반적인 설명입니다. 사실 여부를 확인하세요.</p>
          <p className="break-words whitespace-pre-wrap">{m.general_knowledge}</p>
        </div>
      )}
      {!!m.notes?.length && (
        <ul className="mt-3 space-y-1">
          {m.notes.map((n, i) => (
            <li key={i} className="rounded bg-warning-subtle px-2 py-1 text-xs text-warning-text">
              {n}
            </li>
          ))}
        </ul>
      )}
      {!!m.sources?.length && <Sources sources={m.sources} content={m.content} focus={focus} />}
      {m.mode === "AI" && m.llm_model && (
        <p className="muted mt-2 text-caption">
          로컬 모델 {m.llm_model}
          {m.seconds != null && ` · ${m.seconds}초`}
        </p>
      )}
    </div>
  );
}

function Conversation({ id, onTitle }: { id: string; onTitle: () => void }) {
  const { data, error, setData, reload } = useAsync(() => getChatSession(id), [id], {
    pollMs: 1500,
    shouldPoll: (d) => !!d?.messages.some((m) => m.status === "PENDING"),
  });
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const pending = !!data?.messages.some((m) => m.status === "PENDING");
  const count = data?.messages.length ?? 0;
  useEffect(() => {
    // braces on purpose: scrollIntoView() returns a Promise in newer browsers, and an effect's return value is its cleanup
    end.current?.scrollIntoView({ block: "end" });
  }, [count, pending]);

  const send = async (q: string) => {
    if (!q.trim() || !data) return;
    setSending(true);
    setSendError(null);
    try {
      const r = await askQuestion(id, q.trim());
      setData({ ...data, messages: [...data.messages, r.question, r.answer] });
      setText("");
      if (data.messages.length === 0) onTitle();
      reload(); // starts polling until the answer is ready
    } catch (e) {
      setSendError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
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

  if (error) return <Alert title="대화를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return (
    <div className="flex min-h-[60vh] flex-col">
      <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
        <span className="muted">범위:</span>
        <Badge className="bg-surface-muted text-foreground-secondary">{data.project_name ?? "질문마다 자동 (전체 프로젝트)"}</Badge>
      </div>
      <div className="flex-1 space-y-4">
        {data.messages.length === 0 && (
          <div className="space-y-3 py-6">
            <p className="muted text-sm">회의록·업무·결정·이슈·업무 문서에서 찾아 근거 번호와 함께 답합니다. 기록에 없는 내용은 &lsquo;확인 불가&rsquo;로 답합니다.</p>
            <div className="flex flex-wrap gap-2">
              {EXAMPLE_QUESTIONS.map((q) => (
                <button key={q} type="button" onClick={() => void send(q)} className="rounded-full border border-border-strong px-3 py-1 text-xs hover:bg-surface-muted">
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}
        {data.messages.map((m) =>
          m.role === "user" ? (
            <div key={m.id} className="flex justify-end">
              <p className="max-w-[85%] rounded-2xl rounded-br-sm bg-primary px-3.5 py-2 text-sm break-words whitespace-pre-wrap text-white">{m.content}</p>
            </div>
          ) : (
            <div key={m.id} className="card max-w-full px-4 py-3">
              <Answer m={m} />
            </div>
          ),
        )}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="sticky bottom-0 mt-4 bg-surface pt-2">
        {sendError && <Alert title="질문을 보내지 못했습니다.">{sendError}</Alert>}
        <div className="flex items-end gap-2">
          <textarea
            className="field min-h-[44px] flex-1 resize-y"
            rows={2}
            maxLength={2000}
            placeholder={pending ? "답변을 만드는 중입니다…" : "업무에 대해 질문하세요 (Enter 보내기, Shift+Enter 줄바꿈)"}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
            disabled={pending}
            aria-label="질문"
          />
          <Button type="submit" icon="search" loading={sending} disabled={!text.trim() || pending}>
            질문
          </Button>
        </div>
        <p className="mt-1 text-caption text-muted-foreground">AI는 메일 발송·상태 변경·삭제를 하지 않습니다. 답변은 기록과 대조해 확인하세요.</p>
      </form>
    </div>
  );
}

function NewChat({ onCreated }: { onCreated: (s: ChatSession) => void }) {
  // PHASE 6: starts with the project chosen in the sidebar (the user can still pick "전체")
  const { current: currentProject } = useCurrentProject();
  const [chosen, setChosen] = useState<string | null>(null); // null = follow the sidebar project
  const project = chosen ?? currentProject?.id ?? "";
  const setProject = (v: string) => setChosen(v);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      onCreated(await createChatSession({ project_id: project || null }));
      setChosen(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2">
      <ProjectSelect id="chat-project" value={project} onChange={setProject} emptyLabel="프로젝트 자동 판단 (전체)" />
      <Button className="w-full" icon="plus" onClick={create} loading={busy}>
        새 대화
      </Button>
      {error && <p className="text-xs text-danger-text">{error}</p>}
      <p className="text-caption text-muted-foreground">프로젝트를 고르면 그 대화는 해당 프로젝트 기록만 봅니다.</p>
    </div>
  );
}

function AssistantView() {
  const params = useSearchParams();
  const initial = params.get("session");
  const [current, setCurrent] = useState<string | null>(initial && ID.test(initial) ? initial : null);
  const { data: sessions, error, reload, setData } = useAsync(() => listChatSessions(), []);
  const [confirm, setConfirm] = useState<ChatSession | null>(null);
  const [deleting, setDeleting] = useState(false);
  const active = current ?? sessions?.[0]?.id ?? null;

  const remove = async () => {
    if (!confirm) return;
    setDeleting(true);
    try {
      await deleteChatSession(confirm.id);
      if (sessions) setData(sessions.filter((s) => s.id !== confirm.id));
      if (active === confirm.id) setCurrent(null);
      setConfirm(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <>
      <PageHeader title="AI 어시스턴트" description="내 프로젝트의 회의·업무·결정·이슈·문서를 근거로 답합니다. 일반 지식은 따로 표시합니다. 모든 처리는 이 Mac의 로컬 AI로 합니다." />
      <div className="grid items-start gap-5 lg:grid-cols-[17rem_1fr]">
        <aside className="card space-y-4 p-4 lg:sticky lg:top-16">
          <NewChat
            onCreated={(s) => {
              if (sessions) setData([s, ...sessions]);
              setCurrent(s.id);
            }}
          />
          <div>
            <h2 className="muted mb-1.5 text-xs font-semibold">대화 목록</h2>
            {error && <p className="text-xs text-danger-text">{error.message}</p>}
            {!sessions && !error && <Loading />}
            {sessions && sessions.length === 0 && <p className="muted text-xs">아직 대화가 없습니다.</p>}
            <ul className="max-h-[50vh] space-y-0.5 overflow-y-auto">
              {sessions?.map((s) => (
                <li key={s.id} className="group flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => setCurrent(s.id)}
                    className={cx(
                      "min-w-0 flex-1 rounded-lg px-2.5 py-1.5 text-left text-sm",
                      s.id === active ? "bg-primary-subtle text-primary" : "hover:bg-surface-muted",
                    )}
                  >
                    <span className="block truncate">{s.title}</span>
                    <span className="block truncate text-caption text-muted-foreground">
                      {s.project_name ?? "전체"} · {formatDateTime(s.updated_at)}
                    </span>
                  </button>
                  <button type="button" onClick={() => setConfirm(s)} className="rounded p-1 text-muted-foreground hover:text-danger-text" aria-label={`${s.title} 대화 삭제`} title="대화 삭제">
                    <Icon name="trash" className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>
        <section className="card flex min-h-[calc(100dvh-11rem)] min-w-0 flex-col p-4 sm:p-5">
          {active ? (
            <Conversation key={active} id={active} onTitle={reload} />
          ) : (
            <EmptyState
              icon={MessageSquareText}
              className="my-auto"
              title="대화를 시작하세요"
              description="왼쪽에서 범위(프로젝트 또는 전체)를 고르고 새 대화를 만드세요. 답변의 문장마다 근거 기록이 붙습니다."
            />
          )}
        </section>
      </div>
      <ConfirmDialog
        open={!!confirm}
        title="대화를 삭제할까요?"
        tone="danger"
        confirmLabel="삭제"
        loading={deleting}
        onCancel={() => setConfirm(null)}
        onConfirm={() => void remove()}
      >
        &lsquo;{confirm?.title}&rsquo; 대화의 질문과 답변이 삭제됩니다. 회의록·업무·문서 등 원본 기록에는 영향이 없습니다.
      </ConfirmDialog>
    </>
  );
}

export default function AssistantPage() {
  return (
    <Suspense fallback={<Loading />}>
      <AssistantView />
    </Suspense>
  );
}
