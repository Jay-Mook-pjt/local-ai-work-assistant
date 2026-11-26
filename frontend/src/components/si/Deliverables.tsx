"use client";

import { type ReactNode, useRef, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, ProgressBar, cx } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { LinkPanel } from "@/components/si/LinkPanel";
import { HistoryList, Moves, Sec } from "@/components/si/Requirements";
import { useAsync } from "@/hooks/useAsync";
import { DELIV_STATUSES, DELIV_STATUS_LABEL, DELIV_STATUS_TONE, dueText, fileSize } from "@/lib/deliv";
import { formatDate, formatDateTime, todayIso } from "@/lib/format";
import { can } from "@/lib/si";
import {
  createDeliverable,
  delivGaps,
  deleteDeliverable,
  getDeliverable,
  listDelivTypes,
  listDeliverables,
  moveDeliverable,
  requestDelivApproval,
  updateDeliverable,
  uploadDelivVersion,
} from "@/services/deliv";
import { downloadUrl } from "@/services/knowledge";
import { getAccess, listMembers, listPhases } from "@/services/si";
import { decideApproval } from "@/services/wbs";
import type { DelivStatus, DelivType, Deliverable } from "@/types/deliv";
import type { Member, Phase } from "@/types/si";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const PEOPLE = [
  ["author", "작성자"],
  ["reviewer", "검토자"],
  ["approver", "승인자"],
] as const;

export function DelivStatusBadge({ status, label }: { status: DelivStatus; label?: string }) {
  return <Badge className={DELIV_STATUS_TONE[status]}>{label ?? DELIV_STATUS_LABEL[status]}</Badge>;
}

interface Form {
  title: string;
  type_id: string;
  phase_id: string;
  due_date: string;
  required: boolean;
  description: string;
  author: string;
  author_name: string;
  reviewer: string;
  reviewer_name: string;
  approver: string;
  approver_name: string;
}

const person = (uid: string | null | undefined, name: string | null | undefined) => uid ?? (name ? "__name" : "");
const toForm = (d?: Deliverable | null, preset?: Partial<Form>): Form => ({
  title: d?.title ?? "",
  type_id: d?.type_id ?? "",
  phase_id: d?.phase_id ?? "",
  due_date: d?.due_date ?? "",
  required: d?.required ?? false,
  description: d?.description ?? "",
  author: person(d?.author_user_id, d?.author_name),
  author_name: d?.author_name ?? "",
  reviewer: person(d?.reviewer_user_id, d?.reviewer_name),
  reviewer_name: d?.reviewer_name ?? "",
  approver: person(d?.approver_user_id, d?.approver_name),
  approver_name: d?.approver_name ?? "",
  ...preset,
});

function toBody(f: Form, isNew: boolean) {
  const b: Record<string, unknown> = {
    title: f.title.trim(),
    type_id: f.type_id,
    phase_id: f.phase_id || null,
    due_date: f.due_date || null,
    description: f.description.trim() || null,
  };
  if (!isNew) b.required = f.required;
  for (const [p] of PEOPLE) {
    const v = f[p];
    b[`${p}_user_id`] = v && v !== "__name" ? v : null;
    b[`${p}_name`] = v === "__name" ? f[`${p}_name` as keyof Form] || null : null;
  }
  return b;
}

function DelivDialog({
  projectId,
  id,
  preset,
  types,
  members,
  phases,
  canCreate,
  onClose,
  onSaved,
}: {
  projectId: string;
  id: string | null;
  preset?: Partial<Form>;
  types: DelivType[];
  members: Member[];
  phases: Phase[];
  canCreate: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [tick, setTick] = useState(0);
  const detail = useAsync(() => (id ? getDeliverable(id) : Promise.resolve(null)), [id, tick]);
  const d = detail.data;
  const [f, setF] = useState<Form | null>(id ? null : toForm(null, preset));
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [submitTo, setSubmitTo] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const form = f ?? (d ? toForm(d) : null);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((o) => ({ ...(o ?? toForm(d)), [k]: v }));
  const editable = id ? !!d?.can.edit : canCreate;
  const act = async (fn: () => Promise<unknown>, msg?: string, close = false) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setTick((n) => n + 1);
      setF(null);
      onSaved();
      if (msg) setNotice(msg);
      if (close) onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
      setProgress(null);
    }
  };
  const save = () => {
    if (!form || !form.title.trim()) return setError("산출물 이름을 입력하세요.");
    if (!form.type_id) return setError("유형을 고르세요.");
    if (!id) return void act(() => createDeliverable(projectId, toBody(form, true) as never), undefined, true);
    const b = toBody(form, false);
    const o = toBody(toForm(d), false);
    const diff = Object.fromEntries(Object.entries(b).filter(([k, v]) => o[k] !== v));
    if (!Object.keys(diff).length) return onClose();
    void act(() => updateDeliverable(id, diff), "저장했습니다.");
  };
  const upload = () => {
    const file = fileRef.current?.files?.[0];
    if (!d || !file) return setError("올릴 파일을 고르세요.");
    void act(async () => {
      const r = await uploadDelivVersion(d.id, file, note, setProgress);
      setNote("");
      if (fileRef.current) fileRef.current.value = "";
      return r;
    }, "새 버전을 올렸습니다. 파일 내용은 문서 검색에도 색인됩니다.");
  };
  const personField = (p: "author" | "reviewer" | "approver", label: string): ReactNode => (
    <div key={p} className="space-y-1">
      <label className="text-xs">
        <span className="muted mb-1 block">{label}</span>
        <select className="field py-1.5 text-sm" value={form?.[p] ?? ""} disabled={!editable} onChange={(e) => set(p, e.target.value)}>
          <option value="">미지정</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name ?? m.username}
            </option>
          ))}
          <option value="__name">구성원 아님 (이름 입력)</option>
        </select>
      </label>
      {form?.[p] === "__name" && (
        <input
          className="field py-1 text-xs"
          aria-label={`${label} 이름`}
          maxLength={200}
          placeholder="예: 고객사 QA 팀장"
          value={(form[`${p}_name` as keyof Form] as string) ?? ""}
          disabled={!editable}
          onChange={(e) => set(`${p}_name` as keyof Form, e.target.value as never)}
        />
      )}
    </div>
  );
  const moves = d?.transitions.filter((m) => m.to !== "SUBMITTED") ?? [];
  const canSubmit = d?.transitions.some((m) => m.to === "SUBMITTED");
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={d ? (d.title === d.type_name ? d.title : `${d.type_name} · ${d.title}`) : id ? "산출물" : "산출물 등록"}
      footer={
        <>
          {d?.can.delete && (
            <Button variant="ghost" className="mr-auto text-red-600" disabled={busy} onClick={() => void act(() => deleteDeliverable(d.id), undefined, true)}>
              삭제
            </Button>
          )}
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            닫기
          </Button>
          {editable && (
            <Button onClick={save} loading={busy && progress === null}>
              {id ? "저장" : "등록"}
            </Button>
          )}
        </>
      }
    >
      {!form ? (
        <Loading />
      ) : (
        <div className="space-y-4">
          {detail.error && <Alert>{detail.error.message}</Alert>}
          {error && <Alert>{error}</Alert>}
          {notice && <Alert tone="success">{notice}</Alert>}
          {d && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <DelivStatusBadge status={d.status} label={d.status_label} />
              {d.required && <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">필수</Badge>}
              <span className="muted">
                {d.current_version ? `v${d.current_version}` : "파일 없음"}
                {d.submitted_at && ` · ${formatDate(d.submitted_at)} 제출${d.submitted_to ? ` (${d.submitted_to})` : ""}`}
              </span>
              {d.overdue && <span className="text-xs font-medium text-red-700 dark:text-red-400">제출 예정일 {d.days_overdue}일 지남</span>}
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
            <label className="text-xs">
              <span className="muted mb-1 block">산출물 이름</span>
              <input className="field py-1.5 text-sm" maxLength={300} value={form.title} disabled={!editable} onChange={(e) => set("title", e.target.value)} />
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">유형</span>
              <select className="field py-1.5 text-sm" value={form.type_id} disabled={!editable} onChange={(e) => set("type_id", e.target.value)}>
                <option value="">선택</option>
                {types.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                    {t.required_default ? " (필수)" : ""}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs">
              <span className="muted mb-1 block">프로젝트 단계</span>
              <select className="field py-1.5 text-sm" value={form.phase_id} disabled={!editable} onChange={(e) => set("phase_id", e.target.value)}>
                <option value="">-</option>
                {phases.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">제출 예정일</span>
              <input type="date" className="field py-1.5 text-sm" value={form.due_date} disabled={!editable} onChange={(e) => set("due_date", e.target.value)} />
            </label>
            {id && (
              <label className="flex items-end gap-2 pb-2 text-xs">
                <input type="checkbox" checked={form.required} disabled={!editable} onChange={(e) => set("required", e.target.checked)} /> 필수 산출물
              </label>
            )}
          </div>
          <div className="grid gap-3 sm:grid-cols-3">{PEOPLE.map(([p, l]) => personField(p, l))}</div>
          <label className="block text-xs">
            <span className="muted mb-1 block">설명</span>
            <textarea className="field min-h-14 text-sm" maxLength={5000} value={form.description} disabled={!editable} onChange={(e) => set("description", e.target.value)} />
          </label>

          {d && (
            <Sec title="파일 버전" hint="올린 파일은 프로젝트 문서로도 저장·색인되어 문서 검색과 AI 어시스턴트에서 찾을 수 있습니다.">
              {d.versions.length === 0 && <p className="muted text-xs">아직 올린 파일이 없습니다.</p>}
              <ul className="space-y-1 text-xs">
                {d.versions.map((v) => (
                  <li key={v.version} className="flex flex-wrap items-center gap-2">
                    <b>v{v.version}</b>
                    <a href={downloadUrl(v.document_id)} className="text-indigo-600 hover:underline dark:text-indigo-400">
                      {v.filename}
                    </a>
                    <span className="muted">
                      {fileSize(v.size_bytes)} · {formatDateTime(v.created_at)} {v.created_by}
                      {v.text_status !== "EXTRACTED" && ` · 색인 ${v.text_status === "PENDING" ? "대기" : v.text_status === "NO_TEXT" ? "텍스트 없음" : v.text_status}`}
                    </span>
                    {v.note && <span className="muted">· {v.note}</span>}
                  </li>
                ))}
              </ul>
              {d.can.upload && (
                <div className="flex flex-wrap items-end gap-2">
                  <input ref={fileRef} type="file" accept=".pdf,.docx,.xlsx,.pptx,.txt,.md" className="text-xs" aria-label="올릴 파일" />
                  <input className="field min-w-40 flex-1 py-1 text-xs" placeholder="버전 메모 (선택)" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} aria-label="버전 메모" />
                  <Button variant="secondary" className="px-2.5 py-1 text-xs" disabled={busy} onClick={upload}>
                    새 버전 올리기
                  </Button>
                </div>
              )}
              {progress !== null && <ProgressBar value={Math.round(progress * 100)} />}
              {d.can.upload && (d.status === "APPROVED" || d.status === "SUBMITTED") && (
                <p className="muted text-xs">승인·제출된 산출물에 새 버전을 올리면 다시 ‘검토’ 상태가 됩니다.</p>
              )}
            </Sec>
          )}

          {d && (
            <Sec title="상태 · 승인">
              <Moves moves={moves} busy={busy} onMove={(to, n) => void act(() => moveDeliverable(d.id, to, n), "상태를 바꿨습니다.")} />
              {canSubmit && (
                <div className="flex flex-wrap items-center gap-2">
                  <input className="field w-56 py-1 text-xs" placeholder="제출처 (예: 고객사 PMO)" maxLength={200} value={submitTo} onChange={(e) => setSubmitTo(e.target.value)} aria-label="제출처" />
                  <Button variant="secondary" className="px-2.5 py-1 text-xs" disabled={busy} onClick={() => void act(() => moveDeliverable(d.id, "SUBMITTED", undefined, { submitted_at: todayIso(), submitted_to: submitTo }), "제출 완료로 기록했습니다.")}>
                    → 제출 완료로 기록
                  </Button>
                </div>
              )}
              {d.pending_approval ? (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs dark:border-amber-500/40 dark:bg-amber-500/10">
                  <span>
                    승인 대기 · {d.pending_approval.requested_by} 요청 · {formatDateTime(d.pending_approval.created_at)}
                  </span>
                  {d.can.approve ? (
                    <span className="ml-auto flex gap-1.5">
                      <Button className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, true), "승인했습니다.")}>
                        승인
                      </Button>
                      <Button variant="secondary" className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, false), "승인 요청을 거절했습니다 (검토 상태 유지).")}>
                        거절
                      </Button>
                    </span>
                  ) : (
                    <span className="muted ml-auto">{d.approver ? `${d.approver} 또는 PM이 승인합니다.` : "PM이 승인합니다."}</span>
                  )}
                </div>
              ) : (
                d.can.request_approval && (
                  <Button className="px-2.5 py-1 text-xs" loading={busy} onClick={() => void act(() => requestDelivApproval(d.id), "승인을 요청했습니다.")}>
                    승인 요청
                  </Button>
                )
              )}
            </Sec>
          )}
          {d && (
            <Sec title="추적성 연결" hint="이 산출물이 반영하는 요구사항, 근거가 된 회의 등을 연결합니다.">
              <LinkPanel projectId={projectId} type="DELIVERABLE" id={d.id} canCreate={d.can.upload} />
            </Sec>
          )}
          {d && (
            <Sec title="변경 이력">
              <HistoryList rows={d.history} value={(field, v) => (v === null ? "없음" : field === "status" ? (DELIV_STATUS_LABEL[v as DelivStatus] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v)} />
            </Sec>
          )}
        </div>
      )}
    </Modal>
  );
}

export function DelivTable({ rows, today, onOpen, projectName }: { rows: Deliverable[]; today: string; onOpen: (d: Deliverable) => void; projectName?: (pid: string) => ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[46rem] text-sm">
        <thead>
          <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
            {projectName && <th className="py-1.5 pr-2 font-medium">프로젝트</th>}
            <th className="py-1.5 pr-2 font-medium">유형</th>
            <th className="py-1.5 pr-2 font-medium">산출물</th>
            <th className="py-1.5 pr-2 font-medium">단계</th>
            <th className="py-1.5 pr-2 font-medium">작성자</th>
            <th className="py-1.5 pr-2 font-medium">제출 예정</th>
            <th className="py-1.5 pr-2 font-medium">버전</th>
            <th className="py-1.5 font-medium">상태</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((d) => (
            <tr key={d.id} className="border-b border-slate-100 dark:border-slate-800">
              {projectName && <td className="py-1.5 pr-2 text-xs">{projectName(d.project_id)}</td>}
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">
                {d.type_name}
                {d.required && <span className="muted"> · 필수</span>}
              </td>
              <td className="py-1.5 pr-2">
                <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => onOpen(d)}>
                  {d.title}
                </button>
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{d.phase ?? <span className="muted">-</span>}</td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{d.author ?? <span className="muted">-</span>}</td>
              <td className={cx("py-1.5 pr-2 text-xs whitespace-nowrap tabular-nums", d.overdue && "font-medium text-red-700 dark:text-red-400")}>{dueText(d, today)}</td>
              <td className="py-1.5 pr-2 text-xs">{d.current_version ? `v${d.current_version}` : "-"}</td>
              <td className="py-1.5">
                <DelivStatusBadge status={d.status} label={d.status_label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ProjectDeliverablesTab({ projectId }: { projectId: string }) {
  const [status, setStatus] = useState<DelivStatus | "">("");
  const [typeId, setTypeId] = useState("");
  const list = useAsync(() => listDeliverables(projectId, { status, type_id: typeId }), [projectId, status, typeId]);
  const gaps = useAsync(() => delivGaps(projectId), [projectId, list.data]);
  const types = useAsync(() => listDelivTypes(projectId), [projectId]);
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const members = useAsync(() => listMembers(projectId), [projectId]);
  const phases = useAsync(() => listPhases(projectId), [projectId]);
  const [open, setOpen] = useState<{ id: string | null; preset?: Partial<Form> } | null>(null);
  const canCreate = can(access.data?.permissions, "deliv.edit");
  const g = gaps.data;
  return (
    <div className="space-y-4">
      {g && (
        <Card title="제출 현황">
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
            <span>
              필수 산출물 <b className="tabular-nums">{g.required_done}</b>/{g.required_total} 승인·제출
            </span>
            {DELIV_STATUSES.filter((s) => g.counts[s]).map((s) => (
              <span key={s} className="muted">
                {DELIV_STATUS_LABEL[s]} {g.counts[s]}
              </span>
            ))}
          </div>
          {g.note && <p className="muted mt-2 text-xs">{g.note}</p>}
          {(g.missing.length > 0 || g.overdue.length > 0) && (
            <ul className="mt-3 space-y-1.5 text-sm">
              {g.missing.map((m) => (
                <li key={m.type_id} className="flex flex-wrap items-center gap-2">
                  <Badge className="bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300">누락</Badge>
                  <span className="min-w-0 flex-1">{m.reason}</span>
                  {canCreate && (
                    <Button variant="secondary" className="px-2 py-0.5 text-xs" onClick={() => setOpen({ id: null, preset: { type_id: m.type_id, phase_id: m.phase_id, title: m.type_name } })}>
                      등록
                    </Button>
                  )}
                </li>
              ))}
              {g.overdue.map((o) => (
                <li key={o.id} className="flex flex-wrap items-center gap-2">
                  <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">지연</Badge>
                  <span className="min-w-0 flex-1">
                    {o.title} ({o.type_name}) — 제출 예정일 {formatDate(o.due_date)}보다 {o.days_overdue}일 지남 · {o.status_label}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      <Card
        title="산출물"
        action={
          canCreate ? (
            <Button icon="plus" className="px-3 py-1.5" onClick={() => setOpen({ id: null })}>
              산출물 등록
            </Button>
          ) : undefined
        }
      >
        <div className="mb-3 flex flex-wrap gap-2">
          <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as DelivStatus | "")}>
            <option value="">모든 상태</option>
            {DELIV_STATUSES.map((s) => (
              <option key={s} value={s}>
                {DELIV_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <select className="field w-44 py-1.5 text-sm" aria-label="유형" value={typeId} onChange={(e) => setTypeId(e.target.value)}>
            <option value="">모든 유형</option>
            {types.data?.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        </div>
        {list.error && <Alert>{list.error.message}</Alert>}
        {list.loading && !list.data && <Loading />}
        {list.data && list.data.length === 0 && (
          <EmptyState icon="file" title="산출물이 없습니다" description="요구사항 정의서·설계서·테스트 결과서 등 제출할 산출물을 등록하고 파일 버전을 올리세요." />
        )}
        {list.data && list.data.length > 0 && <DelivTable rows={list.data} today={g?.today ?? todayIso()} onOpen={(d) => setOpen({ id: d.id })} />}
      </Card>
      {open && (
        <DelivDialog
          projectId={projectId}
          id={open.id}
          preset={open.preset}
          types={types.data ?? []}
          members={members.data ?? []}
          phases={phases.data?.phases ?? []}
          canCreate={canCreate}
          onClose={() => setOpen(null)}
          onSaved={list.reload}
        />
      )}
    </div>
  );
}

export { DelivDialog };
