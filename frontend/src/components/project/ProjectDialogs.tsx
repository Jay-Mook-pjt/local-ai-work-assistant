"use client";

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Alert, Badge, Button, Field, Spinner } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { ChipInput } from "@/components/meeting/ListInput";
import { EMPTY_PROJECT, PROJECT_STATUS_LABEL, canConfirmDelete, toInput, validateProject } from "@/lib/project";
import { createProject, deleteProject, getDeletePreview, updateProject } from "@/services/projects";
import { PROJECT_STATUSES, type Project, type ProjectDeletePreview, type ProjectInput, type ProjectStatus } from "@/types/project";

const STATUS_COLORS: Record<ProjectStatus, string> = {
  PLANNED: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  IN_PROGRESS: "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
  ON_HOLD: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  COMPLETED: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
  ARCHIVED: "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};

export function ProjectStatusBadge({ status }: { status: ProjectStatus }) {
  return <Badge className={STATUS_COLORS[status]}>{PROJECT_STATUS_LABEL[status]}</Badge>;
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
    // A page kept hidden by the router (cacheComponents) must not leave an invisible modal blocking the visible page.
    return () => {
      if (d.open) d.close();
    };
  }, [open]);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className={`card m-auto max-h-[90vh] p-0 text-slate-900 backdrop:bg-black/40 dark:text-slate-100 ${wide ? "w-[min(94vw,40rem)]" : "w-[min(92vw,30rem)]"}`}
    >
      <div className="border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
        <h3 className="text-base font-semibold">{title}</h3>
      </div>
      <div className="max-h-[65vh] overflow-y-auto p-5">{children}</div>
      <div className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3 dark:border-slate-800">{footer}</div>
    </dialog>
  );
}

type FormProps = { project?: Project; onClose: () => void; onSaved: (p: Project) => void };

/** Create (project = undefined) or edit a project. Mounted only while open, so every opening starts fresh. */
export function ProjectFormDialog({ open, ...props }: FormProps & { open: boolean }) {
  return open ? <ProjectForm {...props} /> : null;
}

function ProjectForm({ project, onClose, onSaved }: FormProps) {
  const [v, setV] = useState<ProjectInput>(() => (project ? toInput(project) : EMPTY_PROJECT));
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const errorRef = useRef<HTMLDivElement>(null);
  // Server errors (e.g. duplicate code) render below the fold of the scrollable dialog.
  useEffect(() => {
    if (error) errorRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [error]);
  const errors = validateProject(v);
  const set = <K extends keyof ProjectInput>(k: K, val: ProjectInput[K]) => setV((o) => ({ ...o, [k]: val }));

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length) return;
    setSaving(true);
    setError(null);
    try {
      const body = { ...v, name: v.name.trim(), project_code: v.project_code.trim(), start_date: v.start_date || null, end_date: v.end_date || null };
      onSaved(project ? await updateProject(project.id, body) : await createProject(body));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };
  const show = (k: keyof ProjectInput) => (touched ? errors[k] : undefined);

  return (
    <Modal
      open
      onClose={onClose}
      wide
      title={project ? "프로젝트 수정" : "새 프로젝트"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            취소
          </Button>
          <Button onClick={() => void submit()} loading={saving}>
            {project ? "저장" : "만들기"}
          </Button>
        </>
      }
    >
      <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2" noValidate>
        <Field label="프로젝트명" required htmlFor="p-name" error={show("name")}>
          <input id="p-name" className="field" value={v.name} maxLength={200} onChange={(e) => set("name", e.target.value)} />
        </Field>
        <Field label="프로젝트 코드" required htmlFor="p-code" error={show("project_code")} hint="예: BANCA-2026 (삭제 확인에도 사용)">
          <input id="p-code" className="field font-mono" value={v.project_code} maxLength={50} onChange={(e) => set("project_code", e.target.value)} />
        </Field>
        <div className="sm:col-span-2">
          <Field label="설명" htmlFor="p-desc">
            <textarea id="p-desc" className="field min-h-20" value={v.description} maxLength={5000} onChange={(e) => set("description", e.target.value)} />
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="프로젝트 목표" htmlFor="p-goal">
            <textarea id="p-goal" className="field min-h-16" value={v.goal} maxLength={2000} onChange={(e) => set("goal", e.target.value)} placeholder="예: 12월 둘째 주까지 전 상품 테스트 자동화" />
          </Field>
          <Field label="수행 범위" htmlFor="p-scope" hint="계약·제안 기준의 수행 범위 (예: 대출 심사 화면 20본, 배치 5종)">
            <textarea id="p-scope" className="field min-h-16" value={v.scope ?? ""} maxLength={20000} onChange={(e) => set("scope", e.target.value)} />
          </Field>
        </div>
        <Field label="고객사 · 관련 조직" htmlFor="p-cust">
          <input id="p-cust" className="field" value={v.customer_name} maxLength={200} onChange={(e) => set("customer_name", e.target.value)} />
        </Field>
        <Field label="담당자" htmlFor="p-mgr">
          <input id="p-mgr" className="field" value={v.manager} maxLength={200} onChange={(e) => set("manager", e.target.value)} />
        </Field>
        <Field label="시작일" htmlFor="p-start">
          <input id="p-start" type="date" className="field" value={v.start_date ?? ""} max={v.end_date ?? undefined} onChange={(e) => set("start_date", e.target.value || null)} />
        </Field>
        <Field label="종료 예정일" htmlFor="p-end" error={show("end_date")}>
          <input id="p-end" type="date" className="field" value={v.end_date ?? ""} min={v.start_date ?? undefined} onChange={(e) => set("end_date", e.target.value || null)} />
        </Field>
        <Field label="상태" htmlFor="p-status">
          <select id="p-status" className="field" value={v.status} onChange={(e) => set("status", e.target.value as ProjectStatus)}>
            {PROJECT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {PROJECT_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="주요 키워드" htmlFor="p-kw" hint="Enter 또는 쉼표로 추가 · 과거 회의 검색에 사용">
          <ChipInput id="p-kw" value={v.keywords} onChange={(k) => set("keywords", k)} placeholder="예: CheckMATE" />
        </Field>
        <div className="sm:col-span-2">
          <Field label="프로젝트 메모" htmlFor="p-memo" hint="사용자가 직접 적는 메모입니다. AI 분석 결과와 구분되어 저장됩니다.">
            <textarea id="p-memo" className="field min-h-20" value={v.memo} maxLength={20000} onChange={(e) => set("memo", e.target.value)} />
          </Field>
        </div>
        {error && (
          <div ref={errorRef} className="sm:col-span-2">
            <Alert title="저장하지 못했습니다.">{error}</Alert>
          </div>
        )}
      </form>
    </Modal>
  );
}

/**
 * Archive (recommended, keeps everything) or delete. Delete shows exactly what happens,
 * keeps all meetings/minutes (they are only unlinked) and requires the project code.
 */
type RemoveProps = { project: Project; onClose: () => void; onDone: (kind: "archived" | "deleted") => void };

export function RemoveProjectDialog({ open, ...props }: RemoveProps & { open: boolean }) {
  return open ? <RemoveProject {...props} /> : null;
}

function RemoveProject({ project, onClose, onDone }: RemoveProps) {
  const { data: preview, error: previewError } = useAsync<ProjectDeletePreview>(() => getDeletePreview(project.id), [project.id]);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState<"archive" | "delete" | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const error = runError ?? previewError?.message ?? null;

  const run = async (kind: "archive" | "delete") => {
    setBusy(kind);
    setRunError(null);
    try {
      if (kind === "archive") await updateProject(project.id, { ...toInput(project), status: "ARCHIVED" });
      else await deleteProject(project.id, typed.trim());
      onDone(kind === "archive" ? "archived" : "deleted");
    } catch (e) {
      setRunError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="프로젝트 보관 또는 삭제"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={!!busy}>
            취소
          </Button>
          {project.status !== "ARCHIVED" && (
            <Button variant="secondary" onClick={() => void run("archive")} loading={busy === "archive"} disabled={!!busy}>
              보관 (권장)
            </Button>
          )}
          <Button variant="danger" onClick={() => void run("delete")} loading={busy === "delete"} disabled={!!busy || !preview || !!preview.blocked_reason || !canConfirmDelete(typed, project.project_code)}>
            삭제
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-sm">
        <p>
          <b>보관</b>하면 모든 데이터가 그대로 남고 목록에서만 숨겨집니다. 언제든 상태를 바꿔 다시 사용할 수 있습니다.
        </p>
        <Alert tone="info" title="삭제해도 회의록은 삭제되지 않습니다.">
          연결된 회의의 음성·전사문·회의록·후속 업무·DOCX는 모두 남고, 프로젝트 연결만 해제됩니다.
        </Alert>
        {!preview && !error && (
          <p className="muted flex items-center gap-2">
            <Spinner className="h-4 w-4" /> 영향 범위 확인 중…
          </p>
        )}
        {preview?.blocked_reason && <Alert tone="warning">{preview.blocked_reason}</Alert>}
        {preview && (
          <ul className="space-y-1 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
            <li>연결 해제되는 회의: {preview.meetings_unlinked}건 (보존)</li>
            {!!preview.documents_unlinked && <li>연결 해제되는 업무 문서: {preview.documents_unlinked}건 (보존, 검색에서 제외)</li>}
            <li>연결 해제되는 후속 업무: {preview.action_items_unlinked}건 (보존)</li>
            <li className="text-red-700 dark:text-red-400">
              삭제되는 프로젝트 기록: 결정사항 {preview.decisions_deleted} · 이슈 {preview.issues_deleted} · 회의 관계 {preview.relations_deleted} · 프로젝트 메모리 {preview.memories_deleted}
            </li>
          </ul>
        )}
        <Field label={`삭제하려면 프로젝트 코드 ${project.project_code} 를 입력하세요`} htmlFor="del-code">
          <input id="del-code" className="field font-mono" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
        </Field>
        {error && <Alert title="처리하지 못했습니다.">{error}</Alert>}
      </div>
    </Modal>
  );
}
