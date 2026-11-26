"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { applyMemoryProposals, getMemoryProposals, revokeMemoryRecord } from "@/services/projects";
import type { HistoricalContext } from "@/types/meeting";
import { CHANGE_KINDS, type MemoryKind, type MemoryProposal, type MemoryProposals } from "@/types/project";

const KIND_LABEL: Record<MemoryKind, string> = {
  DECISION: "결정사항",
  ISSUE: "이슈",
  SUMMARY: "회의 요약",
  TASK_STATUS: "이전 업무 상태 변경",
  DECISION_CHANGE: "이전 결정 변경",
  ISSUE_STATUS: "이전 이슈 상태 변경",
  TASK_ASSIGNEE: "이전 업무 담당자 변경",
  TASK_DUE: "이전 업무 마감일 변경",
};
const STATE_LABEL: Record<string, string> = {
  PENDING: "대기",
  IN_PROGRESS: "진행 중",
  DONE: "완료",
  COMPLETED: "완료",
  DELAYED: "지연",
  ON_HOLD: "보류",
  CANCELLED: "취소",
  UNKNOWN: "확인 필요",
  OPEN: "미해결",
  RESOLVED: "해결",
  "(CANCELLED)": "취소",
  "(ON_HOLD)": "보류",
};
const SOURCE_LABEL: Record<string, string> = {
  DECISION: "결정사항",
  PROJECT_DECISION: "확정 결정",
  ACTION_ITEM: "업무",
  OPEN_ISSUE: "미결 사항",
  PROJECT_ISSUE: "확정 이슈",
  NEXT_CHECK: "다음 회의 확인",
  SUMMARY: "요약",
  DISCUSSION: "논의",
  TRANSCRIPT: "발언 원문",
  PROJECT_MEMORY: "프로젝트 메모리",
};

/** The past records the AI was given for this analysis ([P#] in the minutes refer to these). */
export function HistoricalContextCard({ ctx }: { ctx: HistoricalContext | null | undefined }) {
  if (!ctx) return null;
  return (
    <Card title={`AI가 참고한 과거 회의 (${ctx.related_meetings.length}건)`}>
      {ctx.related_meetings.length === 0 ? (
        <p className="muted text-sm">참고할 과거 회의가 없었습니다.</p>
      ) : (
        <div className="space-y-4 text-sm">
          <ul className="space-y-1.5">
            {ctx.related_meetings.map((m) => (
              <li key={m.meeting_id}>
                <Link href={`/meetings/${m.meeting_id}`} className="hover:text-indigo-600 dark:hover:text-indigo-400">
                  <span className="muted tabular-nums">{formatDate(m.meeting_date)}</span> {m.meeting_title}
                </Link>
                <p className="muted text-xs">{m.relevance_reason}</p>
              </li>
            ))}
          </ul>
          {ctx.references.length > 0 && (
            <details>
              <summary className="cursor-pointer text-xs font-medium text-indigo-600 dark:text-indigo-400">AI에 전달한 과거 기록 {ctx.references.length}건 보기 (회의록의 [P#] 번호)</summary>
              <ul className="mt-2 space-y-2">
                {ctx.references.map((r) => (
                  <li key={r.ref} id={`ref-${r.ref}`} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
                    <p className="text-xs">
                      <span className="mr-1.5 font-mono font-semibold text-indigo-700 dark:text-indigo-300">[{r.ref}]</span>
                      <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{SOURCE_LABEL[r.source_type] ?? r.source_type}</Badge>{" "}
                      <Link href={`/meetings/${r.meeting_id}`} className="muted hover:text-indigo-600">
                        {formatDate(r.meeting_date)} {r.meeting_title}
                        {r.timestamp && r.timestamp !== "미확인" ? ` [${r.timestamp}]` : ""}
                      </Link>
                    </p>
                    <p className="mt-1">{r.text}</p>
                    {r.source_type === "ACTION_ITEM" && (
                      <p className="muted text-xs">
                        담당 {r.assignee ?? "미확인"} · 기한 {r.deadline ?? "미확인"}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </Card>
  );
}

function ProposalRow({ p, busy, onAnswer }: { p: MemoryProposal; busy: boolean; onAnswer: (action: "accept" | "reject", content?: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(p.content);
  return (
    <li className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
          {p.kind === "TASK_ASSIGNEE" || p.kind === "TASK_DUE" ? "규칙 제안" : "AI 제안"} · {KIND_LABEL[p.kind]}
        </Badge>
        {p.timestamp && p.timestamp !== "미확인" && <span className="muted font-mono text-xs">[{p.timestamp}]</span>}
      </div>
      {p.target && (
        <p className="muted mb-1 text-xs">
          대상:{" "}
          <Link href={`/meetings/${p.target.meeting_id}`} className="underline hover:text-indigo-600">
            {formatDate(p.target.meeting_date)} {p.target.meeting_title}
          </Link>
        </p>
      )}
      {p.kind === "TASK_STATUS" || p.kind === "ISSUE_STATUS" ? (
        <p className="text-sm">
          {p.target?.content} <span className="muted">·</span> <span className="line-through opacity-70">{STATE_LABEL[p.before ?? ""] ?? p.before}</span> →{" "}
          <span className="font-semibold">{STATE_LABEL[p.after ?? ""] ?? p.after}</span>
        </p>
      ) : p.kind === "TASK_ASSIGNEE" || p.kind === "TASK_DUE" ? (
        <div className="space-y-1 text-sm">
          <p>
            {p.target?.content} <span className="muted">·</span> <span className="muted text-xs">{p.kind === "TASK_ASSIGNEE" ? "담당자" : "마감일"} </span>
            <span className="line-through opacity-70">{p.before ?? "없음"}</span> → <span className="font-semibold">{editing ? "" : p.content}</span>
          </p>
          {editing && (
            <input
              type={p.kind === "TASK_DUE" ? "date" : "text"}
              className="field w-48 py-1 text-sm"
              value={text}
              maxLength={200}
              onChange={(e) => setText(e.target.value)}
              aria-label={p.kind === "TASK_ASSIGNEE" ? "변경할 담당자" : "변경할 마감일"}
            />
          )}
          {p.kind === "TASK_DUE" && !editing && <p className="muted text-xs">회의에서 말한 날짜에 회의 연도를 붙였습니다. 연도가 다르면 &lsquo;수정 후 반영&rsquo;으로 고치세요.</p>}
        </div>
      ) : p.kind === "DECISION_CHANGE" ? (
        <div className="space-y-1 text-sm">
          <p>
            <span className="muted text-xs">변경 전 </span>
            <span className="line-through opacity-70">{p.before}</span>
          </p>
          {editing ? (
            <textarea className="field min-h-16 text-sm" value={text} onChange={(e) => setText(e.target.value)} maxLength={5000} aria-label="변경 후 결정" />
          ) : (
            <p>
              <span className="muted text-xs">변경 후 </span>
              <span className="font-semibold">{p.editable ? p.content : (STATE_LABEL[p.after ?? ""] ?? p.after)}</span>
            </p>
          )}
        </div>
      ) : editing ? (
        <textarea className="field min-h-16 text-sm" value={text} onChange={(e) => setText(e.target.value)} maxLength={5000} aria-label="반영할 내용" />
      ) : (
        <p className="text-sm whitespace-pre-wrap">{p.content}</p>
      )}
      {p.evidence && <p className="muted mt-1 text-xs">{p.target ? "이번 회의 근거" : "근거"}: “{p.evidence}”</p>}
      {p.similar_confirmed.length > 0 && (
        <p className="mt-1.5 text-xs text-amber-700 dark:text-amber-400">
          이미 확정된 비슷한 기록이 있습니다:{" "}
          {p.similar_confirmed.map((s) => (
            <Link key={s.record_id} href={`/meetings/${s.meeting_id}`} className="underline">
              {formatDate(s.meeting_date)} “{s.content}”
            </Link>
          ))}{" "}
          — 중복이면 제외하세요.
        </p>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        <Button className="px-2.5 py-1 text-xs" disabled={busy || (editing && !text.trim())} onClick={() => onAnswer("accept", editing && text.trim() !== p.content ? text.trim() : undefined)}>
          {editing ? "수정해서 반영" : p.target ? "변경 승인" : "프로젝트에 반영"}
        </Button>
        {!editing && p.editable !== false && (
          <Button variant="secondary" className="px-2.5 py-1 text-xs" disabled={busy} onClick={() => setEditing(true)}>
            수정 후 반영
          </Button>
        )}
        <Button variant="ghost" className="px-2.5 py-1 text-xs" disabled={busy} onClick={() => onAnswer("reject")}>
          제외
        </Button>
      </div>
    </li>
  );
}

/** STEP 11–13: the user reviews what this meeting adds to the project; only approved items are saved. */
export function ProjectMemoryPanel({ meetingId, projectName }: { meetingId: string; projectName: string }) {
  const { data, error, setData } = useAsync(() => getMemoryProposals(meetingId), [meetingId]);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const run = async (fn: () => Promise<MemoryProposals>) => {
    setBusy(true);
    setFailure(null);
    try {
      setData(await fn());
    } catch (e) {
      setFailure(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  if (error) return <Alert title="프로젝트 반영 정보를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return (
    <Card title={`프로젝트 메모리 반영 · ${projectName}`}>
      <p className="muted mb-4 text-sm">이 회의록에서 프로젝트에 남길 항목입니다. AI 제안은 승인하기 전까지 프로젝트 데이터에 반영되지 않습니다. 회의록을 수정하면 제안도 함께 바뀝니다.</p>
      {failure && (
        <div className="mb-3">
          <Alert title={failure} />
        </div>
      )}
      {!data.has_minutes ? (
        <EmptyState icon="cpu" title="회의록이 생성되면 반영할 항목이 표시됩니다." />
      ) : (
        <div className="space-y-6">
          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">검토 대기 ({data.proposals.length})</h3>
              {/* Bulk approval covers new items only; every change to an earlier record is approved one by one. */}
              {data.proposals.filter((p) => !CHANGE_KINDS.includes(p.kind)).length > 1 && (
                <Button
                  variant="secondary"
                  className="px-2.5 py-1 text-xs"
                  disabled={busy}
                  onClick={() => void run(() => applyMemoryProposals(meetingId, data.proposals.filter((p) => !CHANGE_KINDS.includes(p.kind)).map((p) => ({ key: p.key, action: "accept" }))))}
                >
                  새 항목 모두 반영
                </Button>
              )}
            </div>
            {data.proposals.length ? (
              <div className="space-y-4">
                {[
                  { title: "이전 회의 기록 변경 제안", hint: "이번 회의에서 확인된 진행 상황으로 이전 회의의 업무·결정·이슈를 바꾸자는 제안입니다. 승인해야만 바뀝니다.", items: data.proposals.filter((p) => CHANGE_KINDS.includes(p.kind)) },
                  { title: "이번 회의에서 새로 남길 항목", hint: "", items: data.proposals.filter((p) => !CHANGE_KINDS.includes(p.kind)) },
                ]
                  .filter((g) => g.items.length)
                  .map((g) => (
                    <div key={g.title}>
                      <p className="mb-1 text-xs font-semibold">{g.title}</p>
                      {g.hint && <p className="muted mb-2 text-xs">{g.hint}</p>}
                      <ul className="space-y-2">
                        {g.items.map((p) => (
                          <ProposalRow key={p.key} p={p} busy={busy} onAnswer={(action, content) => void run(() => applyMemoryProposals(meetingId, [{ key: p.key, action, content }]))} />
                        ))}
                      </ul>
                    </div>
                  ))}
              </div>
            ) : (
              <p className="muted text-sm">검토할 항목이 없습니다.</p>
            )}
          </div>
          <div>
            <h3 className="mb-2 text-sm font-semibold">이 회의에서 프로젝트에 반영됨 ({data.confirmed.length})</h3>
            {data.confirmed.length ? (
              <ul className="space-y-2">
                {data.confirmed.map((c) => (
                  <li key={c.id} className="flex items-start justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50/50 p-3 text-sm dark:border-emerald-500/30 dark:bg-emerald-500/5">
                    <div>
                      <Badge className="mb-1 bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">확정 · {KIND_LABEL[c.kind]}</Badge>
                      <p className="whitespace-pre-wrap">{c.content}</p>
                    </div>
                    <Button variant="ghost" className="shrink-0 px-2 py-1 text-xs" disabled={busy} onClick={() => void run(() => revokeMemoryRecord(meetingId, c.id))}>
                      반영 취소
                    </Button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted text-sm">아직 없습니다.</p>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
