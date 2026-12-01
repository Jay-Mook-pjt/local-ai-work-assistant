"use client";

import { KnowledgeClassSection } from "@/components/knowledge/KnowledgeClass";
import { useRef, useState, type FormEvent } from "react";
import { Alert, Badge, Button, Field, Loading, ProgressBar } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { formatBytes, formatDate, formatDateTime } from "@/lib/format";
import { ACCEPT, FILE_TYPE_LABEL, MAX_DOCUMENT_MB, TEXT_STATUS_LABEL, validateDocument } from "@/lib/knowledge";
import { downloadUrl, getDocument, updateDocument, uploadDocument } from "@/services/knowledge";
import { listProjectMeetings } from "@/services/projects";
import type { KnowledgeDocument, TextStatus } from "@/types/knowledge";

const STATUS_TONE: Record<TextStatus, string> = {
  PENDING: "bg-surface-muted text-foreground-secondary",
  EXTRACTED: "bg-success-subtle text-success-text",
  NO_TEXT: "bg-warning-subtle text-warning-text",
  FAILED: "bg-danger-subtle text-danger-text",
};

export function TextStatusBadge({ status }: { status: TextStatus }) {
  return <Badge className={STATUS_TONE[status]}>{TEXT_STATUS_LABEL[status]}</Badge>;
}

function MeetingSelect({ projectId, value, onChange, id }: { projectId: string; value: string; onChange: (v: string) => void; id?: string }) {
  const { data } = useAsync(() => (projectId ? listProjectMeetings(projectId) : Promise.resolve([])), [projectId]);
  return (
    <select id={id} className="field" value={value} onChange={(e) => onChange(e.target.value)} disabled={!projectId}>
      <option value="">없음</option>
      {data?.map((m) => (
        <option key={m.id} value={m.id}>
          {formatDate(m.meeting_date)} · {m.title}
        </option>
      ))}
    </select>
  );
}

type UploadProps = { projectId?: string; onClose: () => void; onUploaded: (d: KnowledgeDocument) => void };

/** Mounted only while open, so every opening starts empty. */
export function UploadDocumentDialog({ open, ...props }: UploadProps & { open: boolean }) {
  return open ? <UploadForm {...props} /> : null;
}

function UploadForm({ projectId: fixedProject, onClose, onUploaded }: UploadProps) {
  const [projectId, setProjectId] = useState(fixedProject ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [meetingId, setMeetingId] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const fileError = file ? validateDocument(file) : null;
  const ready = !!projectId && !!file && !fileError && progress === null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || !file) return;
    setError(null);
    setProgress(0);
    try {
      onUploaded(await uploadDocument(projectId, file, { title, meetingId }, setProgress));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setProgress(null);
    }
  };

  return (
    <Modal
      open
      onClose={progress === null ? onClose : () => undefined}
      title="업무 문서 등록"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={progress !== null}>
            취소
          </Button>
          <Button type="submit" form="doc-upload" icon="upload" disabled={!ready} loading={progress !== null}>
            등록
          </Button>
        </>
      }
    >
      <form id="doc-upload" onSubmit={submit} className="space-y-4">
        {!fixedProject && (
          <Field label="프로젝트" required htmlFor="doc-project" hint="문서는 이 프로젝트 안에서만 검색됩니다.">
            <ProjectSelect id="doc-project" value={projectId} onChange={(v) => (setProjectId(v), setMeetingId(""))} emptyLabel="프로젝트 선택" />
          </Field>
        )}
        <Field label="파일" required htmlFor="doc-file" error={fileError ?? undefined} hint={`PDF · DOCX · XLSX · PPTX · TXT · MD, 최대 ${MAX_DOCUMENT_MB}MB`}>
          <input
            ref={input}
            id="doc-file"
            type="file"
            accept={ACCEPT}
            className="field file:mr-3 file:rounded file:border-0 file:bg-surface-muted file:px-2 file:py-1 file:text-sm"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              setFile(f);
              if (f && !title) setTitle(f.name.replace(/\.[^.]+$/, ""));
            }}
          />
        </Field>
        {file && !fileError && (
          <p className="muted text-xs">
            {file.name} · {formatBytes(file.size)}
          </p>
        )}
        <Field label="문서 제목" htmlFor="doc-title" hint="비워 두면 파일 이름을 씁니다.">
          <input id="doc-title" className="field" maxLength={255} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="관련 회의 (선택)" htmlFor="doc-meeting">
          <MeetingSelect id="doc-meeting" projectId={projectId} value={meetingId} onChange={setMeetingId} />
        </Field>
        {progress !== null && <ProgressBar value={Math.round(progress * 100)} />}
        <p className="muted text-xs">파일은 이 Mac 안에만 저장되며, 내용만 읽어 검색에 씁니다. 매크로·수식·링크는 실행하지 않습니다.</p>
        {error && <Alert title="등록하지 못했습니다.">{error}</Alert>}
      </form>
    </Modal>
  );
}

type DetailProps = { id: string; focusChunk?: string; onClose: () => void; onChanged: (d: KnowledgeDocument) => void };

export function DocumentDetailDialog({ id, ...props }: Omit<DetailProps, "id"> & { id: string | null }) {
  return id ? <DocumentDetail id={id} {...props} /> : null;
}

function DocumentDetail({ id, focusChunk, onClose, onChanged }: DetailProps) {
  const { data, error, setData } = useAsync(() => getDocument(id), [id]);
  const [title, setTitle] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [meetingId, setMeetingId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const t = title ?? data?.title ?? "";
  const p = projectId ?? data?.project_id ?? "";
  const m = meetingId ?? data?.meeting_id ?? "";
  const dirty = !!data && (t.trim() !== data.title || (!!p && p !== (data.project_id ?? "")) || m !== (data.meeting_id ?? ""));

  const save = async () => {
    if (!data) return;
    setSaving(true);
    setSaveError(null);
    try {
      const body: Record<string, string | null> = {};
      if (t.trim() !== data.title) body.title = t.trim();
      if (p && p !== data.project_id) body.project_id = p;
      else if (m !== (data.meeting_id ?? "")) body.meeting_id = m || null;
      const saved = await updateDocument(data.id, body);
      setData({ ...data, ...saved });
      setTitle(null);
      setProjectId(null);
      setMeetingId(null);
      onChanged(saved);
      setNotice(body.project_id ? "프로젝트를 옮겼습니다. 이제 옮긴 프로젝트에서만 검색됩니다." : "저장했습니다.");
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={data ? data.title : "문서"}
      footer={
        <>
          {data && (
            <a href={downloadUrl(data.id)} className="mr-auto self-center text-sm text-primary hover:underline">
              원본 내려받기
            </a>
          )}
          <Button variant="secondary" onClick={onClose}>
            닫기
          </Button>
          <Button onClick={save} disabled={!dirty || !t.trim()} loading={saving}>
            저장
          </Button>
        </>
      }
    >
      {error && <Alert title="문서를 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <TextStatusBadge status={data.text_status} />
            <span className="muted">
              {FILE_TYPE_LABEL[data.file_type]} · {data.original_filename} · {formatBytes(data.size_bytes)}
              {data.page_count != null && ` · ${data.file_type === "pptx" ? "슬라이드" : data.file_type === "xlsx" ? "시트" : "쪽"} ${data.page_count}`}
              {` · 등록 ${formatDateTime(data.uploaded_at)}`}
              {data.uploaded_by && ` (${data.uploaded_by})`}
            </span>
          </div>
          {data.status_message && <Alert tone={data.text_status === "EXTRACTED" ? "info" : "warning"}>{data.status_message}</Alert>}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="문서 제목" htmlFor="dd-title">
              <input id="dd-title" className="field" maxLength={255} value={t} onChange={(e) => setTitle(e.target.value)} />
            </Field>
            <Field label="프로젝트" htmlFor="dd-project" hint={data.project_id ? undefined : "프로젝트가 삭제되어 연결이 없습니다. 검색되지 않습니다."}>
              <ProjectSelect id="dd-project" value={p} onChange={(v) => (setProjectId(v), setMeetingId(""))} emptyLabel="프로젝트 선택" />
            </Field>
            <Field label="관련 회의" htmlFor="dd-meeting" hint={p !== (data.project_id ?? "") ? "프로젝트를 옮기면 관련 회의 연결은 해제됩니다." : undefined}>
              <MeetingSelect id="dd-meeting" projectId={p === (data.project_id ?? "") ? p : ""} value={p === (data.project_id ?? "") ? m : ""} onChange={setMeetingId} />
            </Field>
          </div>
          {saveError && <Alert title="저장하지 못했습니다.">{saveError}</Alert>}
          {notice && <Alert tone="success">{notice}</Alert>}
          {data.project_id && (
            <KnowledgeClassSection
              d={data}
              onChanged={(saved) => {
                setData({ ...data, ...saved });
                onChanged(saved);
              }}
            />
          )}
          <section>
            <h4 className="mb-1.5 text-sm font-semibold">추출한 텍스트 ({data.chunks.length}개 단락 묶음)</h4>
            <p className="muted mb-2 text-xs">검색은 아래 텍스트를 대상으로 합니다. 원본과 다르면 원본 파일을 확인하세요.</p>
            {data.chunks.length ? (
              <ol className="space-y-2">
                {data.chunks.map((c) => (
                  <li
                    key={c.id}
                    ref={(el) => {
                      if (el && c.id === focusChunk) el.scrollIntoView({ block: "center" });
                    }}
                    className={`rounded-lg border px-3 py-2 text-sm ${c.id === focusChunk ? "border-primary bg-primary-subtle/60" : "border-border"}`}
                  >
                    <p className="muted mb-1 text-xs font-medium">{c.location_label}</p>
                    <p className="break-words whitespace-pre-wrap">{c.text}</p>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="muted text-sm">{data.text_status === "PENDING" ? "아직 색인 중입니다." : "추출된 텍스트가 없습니다."}</p>
            )}
          </section>
        </div>
      )}
    </Modal>
  );
}
