"use client";

import { useEffect, useState } from "react";
import { Alert, ConfirmDialog } from "@/components/common/ui";
import { analyzeMeeting, getSettings } from "@/services/meetings";
import type { AnalyzeOptions } from "@/types/meeting";

/**
 * Re-runs the AI analysis, optionally with another LLM, to compare models.
 * The existing transcript is reused when the audio has not changed.
 */
export function ReanalyzeDialog({
  open,
  meetingId,
  currentModel,
  edited,
  hasTranscript,
  projectName,
  previousOptions,
  onClose,
  onQueued,
}: {
  open: boolean;
  meetingId: string;
  currentModel: string | null;
  edited: boolean;
  hasTranscript: boolean;
  /** PHASE 8-5: the meeting's project (null = none → no history options) */
  projectName?: string | null;
  previousOptions?: AnalyzeOptions | null;
  onClose: () => void;
  onQueued: () => void;
}) {
  const [models, setModels] = useState<string[]>([]);
  const [model, setModel] = useState("");
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [retranscribe, setRetranscribe] = useState(false);
  const [useHistory, setUseHistory] = useState(true);
  const [includePending, setIncludePending] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    getSettings()
      .then((s) => {
        if (!alive) return;
        setModels(s.available_models);
        setModel(s.llm_model);
      })
      .catch((e: unknown) => alive && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [open]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await analyzeMeeting(meetingId, {
        llm_model: model || undefined,
        overwrite_edited: confirmOverwrite,
        retranscribe,
        ...(projectName ? { use_project_history: useHistory, include_pending_actions: includePending, history_meeting_ids: previousOptions?.history_meeting_ids ?? null } : {}),
      });
      onQueued();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <ConfirmDialog
      open={open}
      title="AI 분석 다시 실행"
      confirmLabel="다시 분석"
      tone={edited ? "danger" : "primary"}
      loading={busy}
      onCancel={onClose}
      onConfirm={() => void (edited && !confirmOverwrite ? setError("수정한 내용을 덮어쓰는 데 동의해야 합니다.") : submit())}
    >
      <div className="space-y-3 text-slate-700 dark:text-slate-300">
        <label className="block space-y-1.5">
          <span className="text-xs font-medium">LLM 모델</span>
          <select className="field" value={model} onChange={(e) => setModel(e.target.value)}>
            {models.map((m) => (
              <option key={m} value={m}>
                {m}
                {m === currentModel ? " (현재 회의록)" : ""}
              </option>
            ))}
          </select>
        </label>
        {hasTranscript ? (
          <label className="flex items-start gap-2 text-xs">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-indigo-600" checked={retranscribe} onChange={(e) => setRetranscribe(e.target.checked)} />
            <span>
              음성 인식부터 다시 실행 <span className="muted">(용어집·참석자를 바꿨을 때. 끄면 기존 전사문을 그대로 쓰고 AI 분석만 다시 합니다)</span>
            </span>
          </label>
        ) : (
          <p className="text-xs">음성 인식부터 실행합니다.</p>
        )}
        {projectName && (
          <div className="space-y-1.5 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800/60">
            <label className="flex items-start gap-2">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-indigo-600" checked={useHistory} onChange={(e) => setUseHistory(e.target.checked)} />
              <span>
                프로젝트 &lsquo;{projectName}&rsquo;의 과거 회의를 참고해 분석 <span className="muted">(이 회의보다 앞선 회의만)</span>
              </span>
            </label>
            <label className={`flex items-start gap-2 ${useHistory ? "" : "opacity-50"}`}>
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-indigo-600" disabled={!useHistory} checked={includePending} onChange={(e) => setIncludePending(e.target.checked)} />
              <span>미완료 업무 함께 참고</span>
            </label>
          </div>
        )}
        {edited && (
          <label className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-800 dark:border-red-500/30 dark:bg-red-500/10 dark:text-red-300">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-red-600" checked={confirmOverwrite} onChange={(e) => setConfirmOverwrite(e.target.checked)} />
            직접 수정한 회의록이 새 분석 결과로 바뀝니다. 수정 내용은 복구할 수 없습니다.
          </label>
        )}
        {error && <Alert title={error} />}
      </div>
    </ConfirmDialog>
  );
}
