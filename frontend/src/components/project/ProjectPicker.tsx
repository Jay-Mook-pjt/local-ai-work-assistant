"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Alert, Button, Loading } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { TASK_STATUS_LABEL } from "@/lib/project";
import { useDebounced } from "@/hooks/useDebounced";
import { listMeetings, setMeetingProject } from "@/services/meetings";
import { listProjects, searchProjectHistory } from "@/services/projects";
import type { AnalyzeOptions, Meeting } from "@/types/meeting";
import type { HistorySearchInput, PastMeetingRef, TaskStatus } from "@/types/project";

/** Select of usable (non-archived) projects. "" = no project. */
export function ProjectSelect({
  id,
  value,
  onChange,
  disabled,
  emptyLabel = "프로젝트 없음",
}: {
  id?: string;
  value: string;
  onChange: (id: string) => void;
  disabled?: boolean;
  /** label of the "" option (e.g. "프로젝트 선택" where a project is required) */
  emptyLabel?: string;
}) {
  const { data, error } = useAsync(() => listProjects({ status: "ACTIVE" }), []);
  return (
    <>
      <select id={id} className="field" value={value} disabled={disabled || !data} onChange={(e) => onChange(e.target.value)}>
        <option value="">{emptyLabel}</option>
        {data?.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name} ({p.project_code})
          </option>
        ))}
        {/* keep a preselected id visible while loading or if it is no longer listed */}
        {value && data && !data.some((p) => p.id === value) && <option value={value}>선택한 프로젝트 (사용 불가)</option>}
      </select>
      {error && <p className="mt-1 text-xs text-red-600 dark:text-red-400">프로젝트 목록을 불러오지 못했습니다: {error.message}</p>}
    </>
  );
}

/**
 * Earlier meetings of the chosen project ranked against what the user typed (agenda first),
 * plus that project's open tasks, with the Project Memory options for the analysis.
 */
export function ProjectContextSummary({
  projectId,
  query,
  options,
  onOptionsChange,
}: {
  projectId: string;
  query: HistorySearchInput;
  options?: AnalyzeOptions;
  onOptionsChange?: (o: AnalyzeOptions) => void;
}) {
  const key = JSON.stringify(query);
  const debounced = useDebounced(key, 600);
  const { data, error } = useAsync(() => searchProjectHistory(projectId, JSON.parse(debounced) as HistorySearchInput), [projectId, debounced]);
  const opts: AnalyzeOptions = options ?? {};
  const useHistory = opts.use_project_history !== false;
  const includePending = opts.include_pending_actions !== false;
  const explicit = opts.history_meeting_ids ?? null;
  const set = (patch: AnalyzeOptions) => onOptionsChange?.({ ...opts, ...patch });
  if (error) return <Alert title="프로젝트 이력을 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading label="관련 과거 회의 찾는 중…" />;
  const related = data.related_meetings.filter((m) => m.matched_terms.length);
  const others = data.related_meetings.filter((m) => !m.matched_terms.length);
  const shown = [...related, ...others];
  const checked = (id: string) => (explicit ? explicit.includes(id) : true);
  const toggle = (id: string) => {
    const base = explicit ?? shown.map((m) => m.meeting_id);
    set({ history_meeting_ids: base.includes(id) ? base.filter((x) => x !== id) : [...base, id] });
  };
  const selectable = !!onOptionsChange && useHistory;
  const item = (m: PastMeetingRef) => <PastMeetingItem key={m.meeting_id} m={m} checked={selectable ? checked(m.meeting_id) : undefined} onToggle={() => toggle(m.meeting_id)} />;
  return (
    <div className="space-y-4 text-sm">
      {onOptionsChange && data.searched_meetings > 0 && (
        <div className="space-y-1.5 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-indigo-600" checked={useHistory} onChange={(e) => set({ use_project_history: e.target.checked })} />
            <span>과거 회의를 참고해 분석 <span className="muted text-xs">(결정사항·미완료 업무·이슈를 AI에 참고 자료로 전달)</span></span>
          </label>
          <label className={`flex items-start gap-2 ${useHistory ? "" : "opacity-50"}`}>
            <input type="checkbox" className="mt-0.5 h-4 w-4 accent-indigo-600" disabled={!useHistory} checked={includePending} onChange={(e) => set({ include_pending_actions: e.target.checked })} />
            <span>미완료 업무 함께 참고</span>
          </label>
          {explicit && (
            <button type="button" className="text-xs text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => set({ history_meeting_ids: null })}>
              참조할 회의를 자동 선택으로 되돌리기
            </button>
          )}
        </div>
      )}
      {data.searched_meetings === 0 ? (
        <p className="muted">이 프로젝트의 첫 회의입니다. 참고할 과거 회의가 없습니다.</p>
      ) : (
        <div className={useHistory ? "" : "opacity-60"}>
          <p className="mb-1.5 font-medium">
            {selectable ? "참조할 과거 회의" : "관련 과거 회의"} <span className="muted font-normal">({data.searched_meetings}건 중)</span>
          </p>
          {related.length ? (
            <ul className="space-y-2">{related.map(item)}</ul>
          ) : (
            <p className="muted text-xs">{query.agenda?.some((a) => a.trim()) || query.title?.trim() ? "입력한 안건과 관련된 과거 회의를 찾지 못했습니다." : "안건을 입력하면 관련된 과거 회의를 찾아 보여 줍니다."}</p>
          )}
          {others.length > 0 && (
            <>
              <p className="muted mt-3 mb-1 text-xs">미완료 업무가 있거나 가장 최근인 회의</p>
              <ul className="space-y-2">{others.map(item)}</ul>
            </>
          )}
        </div>
      )}
      <div className={useHistory && includePending ? "" : "opacity-60"}>
        <p className="mb-1.5 font-medium">미완료 업무 ({data.pending_action_items.length}건)</p>
        {data.pending_action_items.length ? (
          <ul className="space-y-1.5">
            {data.pending_action_items.slice(0, 6).map((t) => (
              <li key={t.source_record_id}>
                <p>{t.text}</p>
                <p className="muted text-xs">
                  {t.assignee ?? "미확인"} · {t.deadline ?? "미확인"} · {TASK_STATUS_LABEL[t.status as TaskStatus] ?? t.status} ·{" "}
                  <Link href={`/meetings/${t.meeting_id}`} target="_blank" className="hover:text-indigo-600">
                    {formatDate(t.meeting_date)} {t.meeting_title}
                  </Link>
                </p>
              </li>
            ))}
            {data.pending_action_items.length > 6 && <li className="muted text-xs">외 {data.pending_action_items.length - 6}건</li>}
          </ul>
        ) : (
          <p className="muted">없습니다.</p>
        )}
      </div>
      <p className="muted text-xs">
        {onOptionsChange
          ? useHistory
            ? "과거 회의 내용은 이번 회의와 구분된 참고 자료로만 AI에 전달됩니다. 프로젝트 데이터는 회의록을 검토한 뒤 승인한 항목만 반영됩니다."
            : "과거 회의를 참고하지 않고 이번 회의 전사문만으로 분석합니다."
          : "참고용 요약입니다."}
      </p>
    </div>
  );
}

function PastMeetingItem({ m, checked, onToggle }: { m: PastMeetingRef; checked?: boolean; onToggle?: () => void }) {
  return (
    <li className="flex gap-2">
      {checked !== undefined && <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-indigo-600" checked={checked} onChange={onToggle} aria-label={`${m.meeting_title} 참조`} />}
      <div className="min-w-0">
        <Link href={`/meetings/${m.meeting_id}`} target="_blank" className="flex gap-2 hover:text-indigo-600 dark:hover:text-indigo-400">
          <span className="muted shrink-0 tabular-nums">{formatDate(m.meeting_date)}</span>
          <span className="truncate">{m.meeting_title}</span>
        </Link>
        <p className="muted text-xs">{m.relevance_reason}</p>
      </div>
    </li>
  );
}

function Dialog({ open, onClose, title, children, footer }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (open && d && !d.open) d.showModal();
    if (!open && d?.open) d.close();
    return () => {
      if (d?.open) d.close(); // never leave an invisible modal on a page the router keeps hidden
    };
  }, [open]);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className="card m-auto w-[min(92vw,30rem)] p-0 text-slate-900 backdrop:bg-black/40 dark:text-slate-100"
    >
      <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
        <h3 className="text-base font-semibold">{title}</h3>
      </div>
      <div className="max-h-[60vh] overflow-y-auto p-5">{children}</div>
      <div className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-800">{footer}</div>
    </dialog>
  );
}

/** Change which project an existing meeting belongs to. */
export function MeetingProjectDialog({ open, meeting, onClose, onSaved }: { open: boolean; meeting: Meeting; onClose: () => void; onSaved: (m: Meeting) => void }) {
  return open ? <MeetingProjectForm meeting={meeting} onClose={onClose} onSaved={onSaved} /> : null;
}

function MeetingProjectForm({ meeting, onClose, onSaved }: { meeting: Meeting; onClose: () => void; onSaved: (m: Meeting) => void }) {
  const [value, setValue] = useState(meeting.project_id ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      onSaved(await setMeetingProject(meeting.id, value || null));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };
  const unchanged = value === (meeting.project_id ?? "");
  return (
    <Dialog
      open
      onClose={onClose}
      title="프로젝트 연결"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            취소
          </Button>
          <Button onClick={() => void save()} loading={saving} disabled={unchanged}>
            저장
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm">
        <label htmlFor="meeting-project" className="block font-medium">
          이 회의가 속한 프로젝트
        </label>
        <ProjectSelect id="meeting-project" value={value} onChange={setValue} />
        <p className="muted text-xs">회의록·전사문은 그대로이며, 이 회의의 후속 업무도 함께 이동합니다. 보관된 프로젝트는 선택할 수 없습니다.</p>
        {error && <Alert title="변경하지 못했습니다.">{error}</Alert>}
      </div>
    </Dialog>
  );
}

/** Link meetings that have no project yet to this project (multi-select). */
export function LinkMeetingsDialog({ open, projectId, onClose, onLinked }: { open: boolean; projectId: string; onClose: () => void; onLinked: (n: number) => void }) {
  return open ? <LinkMeetingsForm projectId={projectId} onClose={onClose} onLinked={onLinked} /> : null;
}

function LinkMeetingsForm({ projectId, onClose, onLinked }: { projectId: string; onClose: () => void; onLinked: (n: number) => void }) {
  const { data, error } = useAsync(() => listMeetings({ project: "none" }), []);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const toggle = (id: string) =>
    setPicked((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  const save = async () => {
    setSaving(true);
    setFailed(null);
    let ok = 0;
    for (const id of picked) {
      try {
        await setMeetingProject(id, projectId);
        ok++;
      } catch (e) {
        setFailed(e instanceof Error ? e.message : String(e));
      }
    }
    setSaving(false);
    if (ok) onLinked(ok);
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title="기존 회의 연결"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            취소
          </Button>
          <Button onClick={() => void save()} loading={saving} disabled={!picked.size}>
            {picked.size ? `${picked.size}건 연결` : "연결"}
          </Button>
        </>
      }
    >
      {error && <Alert title="회의 목록을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data &&
        (data.length ? (
          <ul className="space-y-1 text-sm">
            <li className="muted mb-2 text-xs">프로젝트가 지정되지 않은 회의만 표시됩니다. 다른 프로젝트의 회의는 해당 회의 화면에서 변경하세요.</li>
            {data.map((m) => (
              <li key={m.id}>
                <label className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800/50">
                  <input type="checkbox" checked={picked.has(m.id)} onChange={() => toggle(m.id)} />
                  <span className="muted shrink-0 tabular-nums">{formatDate(m.meeting_date)}</span>
                  <span className="truncate">{m.title}</span>
                </label>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted text-sm">프로젝트가 지정되지 않은 회의가 없습니다.</p>
        ))}
      {failed && (
        <div className="mt-3">
          <Alert title="일부 회의를 연결하지 못했습니다.">{failed}</Alert>
        </div>
      )}
    </Dialog>
  );
}
