"use client";

import { type ReactNode, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, cx } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { LinkPanel } from "@/components/si/LinkPanel";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { CATEGORIES, CATEGORY_LABEL, PRIORITIES, PRIORITY_LABEL, REQ_STATUSES, REQ_STATUS_LABEL, REQ_STATUS_TONE, SOURCE_LABEL, fieldLabel } from "@/lib/req";
import { can } from "@/lib/si";
import { createRequirement, deleteRequirement, getRequirement, listRequirements, moveRequirement, requestRequirementApproval, updateRequirement } from "@/services/req";
import { getAccess, listMembers } from "@/services/si";
import { decideApproval } from "@/services/wbs";
import type { HistoryRow, Move, ReqCategory, ReqPriority, ReqStatus, Requirement } from "@/types/req";
import type { Member } from "@/types/si";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const APPROVED_LIKE: ReqStatus[] = ["APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED"];

export function StatusBadge({ status, label }: { status: ReqStatus; label?: string }) {
  return <Badge className={REQ_STATUS_TONE[status]}>{label ?? REQ_STATUS_LABEL[status]}</Badge>;
}

export function Sec({ title, children, hint }: { title: string; children: ReactNode; hint?: string }) {
  return (
    <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-800">
      <div>
        <h4 className="text-sm font-semibold">{title}</h4>
        {hint && <p className="muted text-xs">{hint}</p>}
      </div>
      {children}
    </div>
  );
}

export function HistoryList({ rows, value }: { rows: HistoryRow[]; value?: (field: string, v: string | null) => string }) {
  const show = value ?? ((_f: string, v: string | null) => (v === null ? "없음" : v));
  if (!rows.length) return <p className="muted text-xs">변경 이력이 없습니다.</p>;
  return (
    <ul className="max-h-44 space-y-1 overflow-y-auto text-xs">
      {rows.map((h) => (
        <li key={h.id} className="flex flex-wrap gap-x-2">
          <span className="muted w-28 shrink-0 tabular-nums">{formatDateTime(h.at)}</span>
          <span className="min-w-0 flex-1">
            {fieldLabel(h.field)}: {h.old_value === null && (h.field === "title" || h.field === "name") ? `생성 (${h.new_value})` : `${show(h.field, h.old_value)} → ${show(h.field, h.new_value)}`}
            {SOURCE_LABEL[h.source] ? <span className="muted"> · {SOURCE_LABEL[h.source]}</span> : null}
            {h.evidence ? <span className="muted"> · “{h.evidence}”</span> : null}
          </span>
          <span className="muted">{h.changed_by}</span>
        </li>
      ))}
    </ul>
  );
}

/** Status buttons from the server's allowed moves; a move that needs a reason asks for it first. */
export function Moves({ moves, busy, onMove }: { moves: Move[]; busy: boolean; onMove: (to: string, note?: string) => void }) {
  const [pending, setPending] = useState<Move | null>(null);
  const [note, setNote] = useState("");
  if (!moves.length) return null;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-1.5">
        {moves.map((m) => (
          <Button
            key={m.to}
            variant="secondary"
            className="px-2.5 py-1 text-xs"
            disabled={busy}
            onClick={() => (m.note_required ? (setPending(m), setNote("")) : onMove(m.to))}
          >
            → {m.label}
          </Button>
        ))}
      </div>
      {pending && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
          <input className="field min-w-48 flex-1 py-1 text-xs" placeholder={`'${pending.label}' 사유 (필수)`} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} aria-label="사유" />
          <Button className="px-2.5 py-1 text-xs" disabled={!note.trim() || busy} onClick={() => (onMove(pending.to, note.trim()), setPending(null))}>
            {pending.label}
          </Button>
          <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setPending(null)}>
            취소
          </Button>
        </div>
      )}
    </div>
  );
}

interface Form {
  title: string;
  description: string;
  acceptance_criteria: string;
  category: ReqCategory;
  priority: ReqPriority;
  owner: string; // user id | "__name" | ""
  owner_name: string;
}

const toForm = (r?: Requirement | null): Form => ({
  title: r?.title ?? "",
  description: r?.description ?? "",
  acceptance_criteria: r?.acceptance_criteria ?? "",
  category: r?.category ?? "FUNCTIONAL",
  priority: r?.priority ?? "MEDIUM",
  owner: r?.owner_user_id ?? (r?.owner_name ? "__name" : ""),
  owner_name: r?.owner_name ?? "",
});

function body(f: Form) {
  return {
    title: f.title.trim(),
    description: f.description.trim(),
    acceptance_criteria: f.acceptance_criteria.trim() || null,
    category: f.category,
    priority: f.priority,
    owner_user_id: f.owner && f.owner !== "__name" ? f.owner : null,
    owner_name: f.owner === "__name" ? f.owner_name.trim() || null : null,
  };
}

function RequirementDialog({ projectId, id, members, canCreate, onClose, onSaved }: { projectId: string; id: string | null; members: Member[]; canCreate: boolean; onClose: () => void; onSaved: () => void }) {
  const [tick, setTick] = useState(0);
  const detail = useAsync(() => (id ? getRequirement(id) : Promise.resolve(null)), [id, tick]);
  const d = detail.data;
  const [f, setF] = useState<Form | null>(id ? null : toForm());
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const form = f ?? (d ? toForm(d) : null);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((o) => ({ ...(o ?? toForm(d)), [k]: v }));
  const editable = id ? !!d?.can.edit : canCreate;
  const original = d ? body(toForm(d)) : null;
  const changedContent = !!(d && form && (["title", "description", "acceptance_criteria", "category", "priority"] as const).some((k) => body(form)[k] !== original![k]));
  const needsReason = !!d && APPROVED_LIKE.includes(d.status) && changedContent;

  const act = async (fn: () => Promise<unknown>, msg?: string, close = false) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setTick((n) => n + 1);
      setF(null);
      setReason("");
      onSaved();
      if (msg) setNotice(msg);
      if (close) onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const save = () => {
    if (!form || !form.title.trim()) return setError("제목을 입력하세요.");
    if (!id) return void act(() => createRequirement(projectId, body(form)), undefined, true);
    const b = body(form);
    const diff = Object.fromEntries(Object.entries(b).filter(([k, v]) => (original as Record<string, unknown>)[k] !== v));
    if (!Object.keys(diff).length) return onClose();
    if (needsReason && !reason.trim()) return setError("승인된 요구사항의 내용을 바꾸려면 변경 사유를 적으세요.");
    void act(() => updateRequirement(id, { ...diff, change_reason: needsReason ? reason.trim() : null }), needsReason ? "새 버전으로 저장했습니다. 다시 검토·승인을 받으세요." : "저장했습니다.");
  };
  const names = Object.fromEntries(members.map((m) => [m.user_id, m.display_name ?? m.username ?? ""]));
  const showVal = (field: string, v: string | null) =>
    v === null ? "없음" : field === "status" ? (REQ_STATUS_LABEL[v as ReqStatus] ?? v) : field === "owner_user_id" ? (names[v] ?? v) : field === "category" ? (CATEGORY_LABEL[v as ReqCategory] ?? v) : field === "priority" ? (PRIORITY_LABEL[v as ReqPriority] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v.length > 60 ? `${v.slice(0, 60)}…` : v;

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={d ? `${d.req_code} ${d.title}` : id ? "요구사항" : "요구사항 등록"}
      footer={
        <>
          {d?.can.delete && (
            <Button variant="ghost" className="mr-auto text-red-600" disabled={busy} onClick={() => void act(() => deleteRequirement(d.id), undefined, true)}>
              삭제
            </Button>
          )}
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            닫기
          </Button>
          {editable && (
            <Button onClick={save} loading={busy}>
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
              <StatusBadge status={d.status} label={d.status_label} />
              <span className="muted">v{d.current_version}{d.versions.length ? ` · 승인된 버전 ${d.versions.length}개` : " · 아직 승인 전"}</span>
              {d.source !== "MANUAL" && <span className="muted">출처: {d.source === "MEETING" ? "회의" : d.source === "CHANGE_REQUEST" ? "변경 요청" : "문서"}</span>}
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-[1fr_8rem_7rem]">
            <label className="text-xs">
              <span className="muted mb-1 block">제목</span>
              <input className="field py-1.5 text-sm" maxLength={300} value={form.title} disabled={!editable} onChange={(e) => set("title", e.target.value)} />
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">분류</span>
              <select className="field py-1.5 text-sm" value={form.category} disabled={!editable} onChange={(e) => set("category", e.target.value as ReqCategory)}>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {CATEGORY_LABEL[c]}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">우선순위</span>
              <select className="field py-1.5 text-sm" value={form.priority} disabled={!editable} onChange={(e) => set("priority", e.target.value as ReqPriority)}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className="block text-xs">
            <span className="muted mb-1 block">설명</span>
            <textarea className="field min-h-20 text-sm" maxLength={20000} value={form.description} disabled={!editable} onChange={(e) => set("description", e.target.value)} />
          </label>
          <label className="block text-xs">
            <span className="muted mb-1 block">인수 기준 (어떻게 확인하면 충족인지)</span>
            <textarea className="field min-h-14 text-sm" maxLength={10000} value={form.acceptance_criteria} disabled={!editable} onChange={(e) => set("acceptance_criteria", e.target.value)} />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs">
              <span className="muted mb-1 block">담당자</span>
              <select className="field py-1.5 text-sm" value={form.owner} disabled={!editable} onChange={(e) => set("owner", e.target.value)}>
                <option value="">미지정</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.display_name ?? m.username}
                  </option>
                ))}
                <option value="__name">구성원 아님 (이름 입력)</option>
              </select>
            </label>
            {form.owner === "__name" && (
              <label className="text-xs">
                <span className="muted mb-1 block">담당자 이름</span>
                <input className="field py-1.5 text-sm" maxLength={200} value={form.owner_name} disabled={!editable} onChange={(e) => set("owner_name", e.target.value)} />
              </label>
            )}
          </div>
          {needsReason && (
            <label className="block rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs dark:border-amber-500/40 dark:bg-amber-500/10">
              <span className="mb-1 block font-medium">승인된 내용을 바꿉니다 — v{(d?.current_version ?? 0) + 1}로 저장되고 다시 검토·승인을 받아야 합니다. 변경 사유 (필수)</span>
              <input className="field py-1.5 text-sm" maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}

          {d && (
            <Sec title="상태 · 승인">
              {d.verification && ["APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED"].includes(d.status) && (
                <p className="text-xs">
                  <span className="muted">검증 테스트: </span>
                  {d.verification.cases.length === 0
                    ? "연결된 테스트 케이스 없음"
                    : `${d.verification.state_label} — ${d.verification.cases.map((c) => `${c.tc_code} ${c.latest_result_label}`).join(", ")}`}
                  {d.status === "IMPLEMENTED" && !d.verification.passed && <span className="muted"> · 테스트 통과 없이 검증 완료로 바꾸려면 사유가 필요합니다.</span>}
                </p>
              )}
              <Moves moves={d.transitions} busy={busy} onMove={(to, note) => void act(() => moveRequirement(d.id, to, note), "상태를 바꿨습니다.")} />
              {d.pending_approval ? (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs dark:border-amber-500/40 dark:bg-amber-500/10">
                  <span>
                    승인 대기 · {d.pending_approval.requested_by} 요청 · {formatDateTime(d.pending_approval.created_at)}
                  </span>
                  {d.can.approve && (
                    <span className="ml-auto flex gap-1.5">
                      <Button className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, true), "승인했습니다.")}>
                        승인
                      </Button>
                      <Button variant="secondary" className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, false), "승인 요청을 거절했습니다 (검토 상태 유지).")}>
                        거절
                      </Button>
                    </span>
                  )}
                </div>
              ) : (
                d.can.request_approval && (
                  <Button className="px-2.5 py-1 text-xs" loading={busy} onClick={() => void act(() => requestRequirementApproval(d.id), "승인을 요청했습니다.")}>
                    승인 요청
                  </Button>
                )
              )}
              {d.diff_from_approved.length > 0 && (
                <div className="text-xs">
                  <p className="muted mb-1">마지막 승인 버전과 다른 내용</p>
                  <ul className="space-y-1">
                    {d.diff_from_approved.map((x) => (
                      <li key={x.field}>
                        <b>{fieldLabel(x.field)}</b>: <span className="line-through opacity-60">{showVal(x.field, x.approved)}</span> → {showVal(x.field, x.current)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Sec>
          )}
          {d && d.versions.length > 0 && (
            <Sec title="승인된 버전">
              <ul className="space-y-1 text-xs">
                {d.versions.map((v) => (
                  <li key={v.version}>
                    <b>v{v.version}</b> · {formatDate(v.approved_at)} {v.approved_by} 승인{v.change_reason ? ` · 사유: ${v.change_reason}` : ""}
                    <span className="muted"> · {String(v.snapshot.title ?? "")}</span>
                  </li>
                ))}
              </ul>
            </Sec>
          )}
          {d && (
            <Sec title="추적성 연결" hint="이 요구사항을 구현하는 WBS·업무, 도출된 회의 등을 연결합니다. 변경 요청의 영향 분석이 이 연결을 따라갑니다.">
              <LinkPanel projectId={projectId} type="REQUIREMENT" id={d.id} canCreate={d.can.edit} />
            </Sec>
          )}
          {d && (
            <Sec title="변경 이력">
              <HistoryList rows={d.history} value={showVal} />
            </Sec>
          )}
        </div>
      )}
    </Modal>
  );
}

export function ProjectRequirementsTab({ projectId }: { projectId: string }) {
  const [status, setStatus] = useState<ReqStatus | "">("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const list = useAsync(() => listRequirements(projectId, { status, category, q }), [projectId, status, category, q]);
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const members = useAsync(() => listMembers(projectId), [projectId]);
  const [open, setOpen] = useState<string | null | undefined>(undefined); // undefined = closed, null = new
  const canCreate = can(access.data?.permissions, "req.edit");
  return (
    <Card
      title="요구사항"
      action={
        canCreate ? (
          <Button icon="plus" className="px-3 py-1.5" onClick={() => setOpen(null)}>
            요구사항 등록
          </Button>
        ) : undefined
      }
    >
      <div className="mb-3 flex flex-wrap gap-2">
        <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as ReqStatus | "")}>
          <option value="">모든 상태</option>
          {REQ_STATUSES.map((s) => (
            <option key={s} value={s}>
              {REQ_STATUS_LABEL[s]}
            </option>
          ))}
        </select>
        <select className="field w-32 py-1.5 text-sm" aria-label="분류" value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">모든 분류</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {CATEGORY_LABEL[c]}
            </option>
          ))}
        </select>
        <input className="field max-w-xs py-1.5 text-sm" placeholder="ID·제목·설명 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="검색" />
      </div>
      {list.error && <Alert>{list.error.message}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && (
        <EmptyState icon="file" title="요구사항이 없습니다" description={canCreate ? "고객 요구사항을 등록하면 REQ-001부터 번호가 붙습니다." : "PM·PL이 요구사항을 등록하면 여기에 표시됩니다."} />
      )}
      {list.data && list.data.length > 0 && <RequirementTable rows={list.data} onOpen={setOpen} />}
      {open !== undefined && (
        <RequirementDialog projectId={projectId} id={open} members={members.data ?? []} canCreate={canCreate} onClose={() => setOpen(undefined)} onSaved={list.reload} />
      )}
    </Card>
  );
}

export function RequirementTable({ rows, onOpen, projectName }: { rows: Requirement[]; onOpen: (id: string) => void; projectName?: (pid: string) => ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm">
        <thead>
          <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
            {projectName && <th className="py-1.5 pr-2 font-medium">프로젝트</th>}
            <th className="py-1.5 pr-2 font-medium">ID</th>
            <th className="py-1.5 pr-2 font-medium">제목</th>
            <th className="py-1.5 pr-2 font-medium">분류</th>
            <th className="py-1.5 pr-2 font-medium">우선순위</th>
            <th className="py-1.5 pr-2 font-medium">담당</th>
            <th className="py-1.5 pr-2 font-medium">버전</th>
            <th className="py-1.5 font-medium">상태</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className="border-b border-slate-100 dark:border-slate-800">
              {projectName && <td className="py-1.5 pr-2 text-xs">{projectName(r.project_id)}</td>}
              <td className="py-1.5 pr-2 font-mono text-xs whitespace-nowrap">{r.req_code}</td>
              <td className="py-1.5 pr-2">
                <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => onOpen(r.id)}>
                  {r.title}
                </button>
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{r.category_label}</td>
              <td className={cx("py-1.5 pr-2 text-xs whitespace-nowrap", r.priority === "HIGH" && "font-semibold text-red-700 dark:text-red-400")}>{PRIORITY_LABEL[r.priority]}</td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{r.owner ?? <span className="muted">-</span>}</td>
              <td className="py-1.5 pr-2 text-xs">v{r.current_version}</td>
              <td className="py-1.5">
                <StatusBadge status={r.status} label={r.status_label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export { RequirementDialog };
