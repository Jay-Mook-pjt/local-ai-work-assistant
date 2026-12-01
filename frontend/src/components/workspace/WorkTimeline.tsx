"use client";

// Role-based workspace PHASE 5 — a work item's record: comments, work records and code reference paths written by people,
// with the item's change history in one timeline (newest first). A code path is text only; nothing opens or reads it.

import { useState } from "react";
import { Badge, Button, Callout, Dialog, Input, NativeSelect, Textarea, notify } from "@/components/ui";
import { formatDateTime } from "@/lib/format";
import { BODY_MAX, LOG_KIND_LABEL, PATH_MAX, logError } from "@/lib/workDetail";
import { addWorkLog, deleteWorkLog } from "@/services/work";
import type { LogKind, TimelineEntry } from "@/types/work";
import type { WorkKind } from "@/types/workspace";

const TONE: Record<LogKind, "neutral" | "primary" | "info"> = { COMMENT: "neutral", WORK: "primary", CODE_REF: "info" };

function Composer({ kind, id, onAdded }: { kind: WorkKind; id: string; onAdded: () => void }) {
  const [logKind, setLogKind] = useState<LogKind>("COMMENT");
  const [body, setBody] = useState("");
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    const err = logError(logKind, body, path);
    setError(err);
    if (err) return;
    setBusy(true);
    try {
      await addWorkLog(kind, id, { kind: logKind, body: body.trim(), ref_path: logKind === "CODE_REF" ? path.trim() : null });
      setBody("");
      setPath("");
      onAdded();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <NativeSelect aria-label="기록 종류" value={logKind} onChange={(e) => setLogKind(e.target.value as LogKind)} className="w-36">
          {(Object.keys(LOG_KIND_LABEL) as LogKind[]).map((k) => (
            <option key={k} value={k}>
              {LOG_KIND_LABEL[k]}
            </option>
          ))}
        </NativeSelect>
        {logKind === "CODE_REF" && (
          <Input aria-label="코드 경로" placeholder="src/pay/api.py:42" maxLength={PATH_MAX} value={path} onChange={(e) => setPath(e.target.value)} className="min-w-0 flex-1 font-mono" />
        )}
      </div>
      <Textarea
        aria-label="기록 내용"
        rows={3}
        maxLength={BODY_MAX}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        placeholder={logKind === "WORK" ? "오늘 한 일, 확인한 내용" : logKind === "CODE_REF" ? "이 코드에 대한 설명 (선택)" : "댓글"}
      />
      {error && <Callout tone="danger">{error}</Callout>}
      <div className="flex justify-end">
        <Button variant="primary" size="sm" loading={busy} onClick={() => void submit()}>
          기록 남기기
        </Button>
      </div>
    </div>
  );
}

export function WorkTimeline({ kind, id, entries, canWrite, onChanged }: { kind: WorkKind; id: string; entries: TimelineEntry[]; canWrite: boolean; onChanged: () => void }) {
  const [removing, setRemoving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const remove = async () => {
    if (!removing) return;
    setBusy(true);
    try {
      await deleteWorkLog(removing);
      setRemoving(null);
      onChanged();
    } catch (e) {
      notify.error("기록을 지우지 못했습니다.", e instanceof Error ? e.message : undefined);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-4">
      {canWrite ? <Composer kind={kind} id={id} onAdded={onChanged} /> : <p className="text-small text-muted-foreground">이 프로젝트에서 업무 기록을 남길 권한이 없습니다.</p>}
      {entries.length === 0 ? (
        <p className="text-small text-muted-foreground">아직 기록이 없습니다.</p>
      ) : (
        <ol className="space-y-2">
          {entries.map((e, i) =>
            e.type === "LOG" ? (
              <li key={e.id} className="rounded-md border border-border px-3 py-2.5">
                <div className="flex flex-wrap items-center gap-2 text-caption text-muted-foreground">
                  <Badge tone={TONE[e.kind]}>{e.kind_label}</Badge>
                  <span className="font-medium text-foreground">{e.by}</span>
                  <span className="tabular-nums">{formatDateTime(e.at)}</span>
                  {e.mine && (
                    <button type="button" className="ml-auto hover:text-danger-text" onClick={() => setRemoving(e.id)} aria-label="이 기록 지우기">
                      지우기
                    </button>
                  )}
                </div>
                {e.ref_path && <p className="mt-1.5 rounded-xs bg-surface-muted px-2 py-1 font-mono text-small break-all">{e.ref_path}</p>}
                {e.body && <p className="mt-1.5 text-body break-words whitespace-pre-wrap">{e.body}</p>}
              </li>
            ) : (
              <li key={`c-${i}`} className="flex flex-wrap items-baseline gap-x-2 px-3 text-small text-muted-foreground">
                <span className="font-medium text-foreground-secondary">{e.what}</span>
                <span className="break-all">
                  {e.old} → <span className="text-foreground">{e.new}</span>
                </span>
                <span>· {e.by}</span>
                <span className="tabular-nums">· {formatDateTime(e.at)}</span>
                {e.note && <span className="basis-full break-words">“{e.note}”</span>}
              </li>
            ),
          )}
        </ol>
      )}
      <Dialog
        open={removing !== null}
        onClose={() => setRemoving(null)}
        title="이 기록을 지울까요?"
        description="목록에서 사라집니다. 기록 자체는 감사용으로 보관됩니다."
        footer={
          <>
            <Button variant="secondary" onClick={() => setRemoving(null)}>
              취소
            </Button>
            <Button variant="danger" loading={busy} onClick={() => void remove()}>
              지우기
            </Button>
          </>
        }
      >
        {null}
      </Dialog>
    </div>
  );
}
