"use client";

import { type ReactNode, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, cx } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { HistoryList, Moves, Sec } from "@/components/si/Requirements";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { CR_STATUSES, CR_STATUS_LABEL, CR_STATUS_TONE, CR_TYPES, CR_TYPE_LABEL, IMPACT_KINDS, IMPACT_LABEL, IMPACT_TARGETS, ORIGIN_LABEL, impactSummary } from "@/lib/req";
import { can } from "@/lib/si";
import {
  addImpact,
  analyseChangeRequest,
  createChangeRequest,
  decideImpact,
  getChangeRequest,
  listChangeRequests,
  moveChangeRequest,
  requestCrApproval,
  traceObjects,
  updateChangeRequest,
} from "@/services/req";
import { analyseCrWithAi } from "@/services/ai";
import { getAccess } from "@/services/si";
import { decideApproval } from "@/services/wbs";
import type { ChangeRequest, CrStatus, CrType, Impact, ImpactKind, ObjType } from "@/types/req";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TYPE_LABEL: Partial<Record<ObjType, string>> = { REQUIREMENT: "요구사항", WBS: "WBS", TASK: "회의 업무", DELIVERABLE: "산출물", DECISION: "결정사항" };

export function CrStatusBadge({ status, label }: { status: CrStatus; label?: string }) {
  return <Badge className={CR_STATUS_TONE[status]}>{label ?? CR_STATUS_LABEL[status]}</Badge>;
}

interface Form {
  title: string;
  cr_type: CrType;
  reason: string;
  description: string;
  before_text: string;
  after_text: string;
  requester_name: string;
  requested_at: string;
  estimated_days: string;
}

const toForm = (c?: Omit<ChangeRequest, "impacts"> | null): Form => ({
  title: c?.title ?? "",
  cr_type: c?.cr_type ?? "SCOPE_CHANGE",
  reason: c?.reason ?? "",
  description: c?.description ?? "",
  before_text: c?.before_text ?? "",
  after_text: c?.after_text ?? "",
  requester_name: c?.requester_name ?? "",
  requested_at: c?.requested_at ?? "",
  estimated_days: c?.estimated_days === null || c?.estimated_days === undefined ? "" : String(c.estimated_days),
});

const toBody = (f: Form) => ({
  title: f.title.trim(),
  cr_type: f.cr_type,
  reason: f.reason.trim(),
  description: f.description.trim(),
  before_text: f.before_text.trim() || null,
  after_text: f.after_text.trim() || null,
  requester_name: f.requester_name.trim() || undefined,
  requested_at: f.requested_at || null,
  estimated_days: f.estimated_days === "" ? null : Number(f.estimated_days),
});

/** Pick one object (type + item) of the project. */
function ObjectPicker({ projectId, types, onPick, label, busy, withKind }: { projectId: string; types: ObjType[]; onPick: (t: ObjType, id: string, kind: ImpactKind) => void; label: string; busy: boolean; withKind?: boolean }) {
  const [type, setType] = useState<ObjType>(types[0]);
  const [id, setId] = useState("");
  const [kind, setKind] = useState<ImpactKind>("MODIFY");
  const objs = useAsync(() => traceObjects(projectId, type), [projectId, type]);
  return (
    <div className="flex flex-wrap items-end gap-1.5">
      <select className="field w-28 py-1 text-xs" aria-label="대상 유형" value={type} onChange={(e) => (setType(e.target.value as ObjType), setId(""))}>
        {types.map((t) => (
          <option key={t} value={t}>
            {TYPE_LABEL[t] ?? t}
          </option>
        ))}
      </select>
      <select className="field min-w-48 flex-1 py-1 text-xs" aria-label="대상" value={id} onChange={(e) => setId(e.target.value)}>
        <option value="">대상 선택</option>
        {objs.data?.map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </select>
      {withKind && (
        <select className="field w-28 py-1 text-xs" aria-label="영향 종류" value={kind} onChange={(e) => setKind(e.target.value as ImpactKind)}>
          {IMPACT_KINDS.map((k) => (
            <option key={k} value={k}>
              {IMPACT_LABEL[k]}
            </option>
          ))}
        </select>
      )}
      <Button variant="secondary" className="px-2 py-1 text-xs" disabled={!id || busy} onClick={() => (onPick(type, id, kind), setId(""))}>
        {label}
      </Button>
    </div>
  );
}

function ImpactRow({ i, editable, busy, onDecide }: { i: Impact; editable: boolean; busy: boolean; onDecide: (status: "CONFIRMED" | "DISMISSED") => void }) {
  const path = i.evidence?.path ?? [];
  return (
    <tr className={cx("border-b border-slate-100 align-top dark:border-slate-800", (i.status === "DISMISSED" || i.status === "SUPERSEDED") && "opacity-50")}>
      <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{i.type_label}</td>
      <td className="py-1.5 pr-2 text-xs">
        {i.label}
        {path.length > 1 && (
          <p className="muted text-[11px]">
            경로: {path.map((p, k) => (k === 0 ? p.label : ` → (${p.relation === "IMPLEMENTS" ? "구현" : p.relation === "DEPENDS_ON" ? (p.type === "WBS" ? "선후행" : "의존") : p.relation === "VALIDATES" ? "검증" : "관련"}) ${p.label}`)).join("")}
          </p>
        )}
        {i.origin === "AI" && i.evidence?.reason && <p className="text-[11px] text-indigo-700 dark:text-indigo-300">AI: {String(i.evidence.reason)}</p>}
        {i.description && <p className="muted text-[11px]">{i.description}</p>}
      </td>
      <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{i.impact_label}</td>
      <td className="py-1.5 pr-2 text-xs whitespace-nowrap">
        {ORIGIN_LABEL[i.origin]}
        {i.depth > 0 && <span className="muted"> · {i.depth}단계</span>}
        {i.confidence !== null && <span className="muted"> · {Math.round(i.confidence * 100)}%</span>}
      </td>
      <td className="py-1.5 pr-2 text-xs whitespace-nowrap">
        {i.status === "PROPOSED" ? <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">제안</Badge> : i.status === "CONFIRMED" ? "확정" : i.status === "DISMISSED" ? "제외" : "해당 없음"}
      </td>
      <td className="py-1 text-right whitespace-nowrap">
        {editable && i.status !== "SUPERSEDED" && (
          <>
            {i.status !== "CONFIRMED" && (
              <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={busy} onClick={() => onDecide("CONFIRMED")}>
                확정
              </Button>
            )}
            {i.status !== "DISMISSED" && (
              <Button variant="ghost" className="px-2 py-0.5 text-xs" disabled={busy} onClick={() => onDecide("DISMISSED")}>
                제외
              </Button>
            )}
          </>
        )}
      </td>
    </tr>
  );
}

function CrDialog({ projectId, id, canCreate, onClose, onSaved }: { projectId: string; id: string | null; canCreate: boolean; onClose: () => void; onSaved: () => void }) {
  const [tick, setTick] = useState(0);
  const detail = useAsync(() => (id ? getChangeRequest(id) : Promise.resolve(null)), [id, tick], {
    pollMs: 3000,
    shouldPoll: (x) => !!x?.ai_job && ["PENDING", "RUNNING"].includes(x.ai_job.status),
  });
  const d = detail.data;
  const [f, setF] = useState<Form | null>(id ? null : toForm());
  const [targets, setTargets] = useState<{ type: ObjType; id: string; kind: ImpactKind; label: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const form = f ?? (d ? toForm(d) : null);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setF((o) => ({ ...(o ?? toForm(d)), [k]: v }));
  const editable = id ? !!d?.can.edit : canCreate;
  const act = async (fn: () => Promise<unknown>, msg?: string | ((r: unknown) => string), close = false) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await fn();
      setTick((n) => n + 1);
      setF(null);
      onSaved();
      if (msg) setNotice(typeof msg === "function" ? msg(r) : msg);
      if (close) onClose();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const save = () => {
    if (!form || !form.title.trim()) return setError("제목을 입력하세요.");
    if (!id) return void act(() => createChangeRequest(projectId, { ...toBody(form), targets: targets.map((t) => ({ type: t.type, id: t.id, impact_kind: t.kind })) } as never), undefined, true);
    const b = toBody(form);
    const o = toBody(toForm(d));
    const diff = Object.fromEntries(Object.entries(b).filter(([k, v]) => (o as Record<string, unknown>)[k] !== v));
    if (!Object.keys(diff).length) return onClose();
    void act(() => updateChangeRequest(id, diff), "저장했습니다.");
  };
  const proposed = d?.impacts.filter((i) => i.status === "PROPOSED").length ?? 0;
  const text = (k: keyof Form, label: string, rows = 2, max = 10000): ReactNode => (
    <label className="block text-xs">
      <span className="muted mb-1 block">{label}</span>
      <textarea className="field text-sm" style={{ minHeight: `${rows * 1.6 + 1}rem` }} maxLength={max} value={form?.[k] ?? ""} disabled={!editable} onChange={(e) => set(k, e.target.value)} />
    </label>
  );
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={d ? `${d.cr_code} ${d.title}` : id ? "변경 요청" : "변경 요청 등록"}
      footer={
        <>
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
              <CrStatusBadge status={d.status} label={d.status_label} />
              <span className="muted">
                {d.requester_name} 요청 · {d.requested_at ? formatDate(d.requested_at) : "-"}
                {d.decided_by && ` · ${d.decided_by} ${d.status === "WITHDRAWN" ? "철회" : "결정"}${d.decision_note ? `: ${d.decision_note}` : ""}`}
              </span>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
            <label className="text-xs">
              <span className="muted mb-1 block">제목</span>
              <input className="field py-1.5 text-sm" maxLength={300} value={form.title} disabled={!editable} onChange={(e) => set("title", e.target.value)} />
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">유형</span>
              <select className="field py-1.5 text-sm" value={form.cr_type} disabled={!editable} onChange={(e) => set("cr_type", e.target.value as CrType)}>
                {CR_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {CR_TYPE_LABEL[t]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {text("reason", "변경 사유")}
          {text("description", "내용", 3, 20000)}
          <div className="grid gap-3 sm:grid-cols-2">
            {text("before_text", "변경 전")}
            {text("after_text", "변경 후")}
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs">
              <span className="muted mb-1 block">요청자 (고객 담당자 등)</span>
              <input className="field py-1.5 text-sm" maxLength={200} value={form.requester_name} placeholder="비우면 본인" disabled={!editable} onChange={(e) => set("requester_name", e.target.value)} />
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">요청일</span>
              <input type="date" className="field py-1.5 text-sm" value={form.requested_at} disabled={!editable} onChange={(e) => set("requested_at", e.target.value)} />
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">추가 작업 일수 (추정)</span>
              <input type="number" min={0} max={365} className="field py-1.5 text-sm" value={form.estimated_days} disabled={!editable} onChange={(e) => set("estimated_days", e.target.value)} />
            </label>
          </div>

          {!id && (
            <Sec title="변경 대상" hint="이 변경이 직접 바꾸는 요구사항·WBS 등을 지정하세요. 제출 뒤 영향 분석이 여기서부터 추적성 연결을 따라갑니다.">
              <ul className="space-y-1 text-xs">
                {targets.map((t, k) => (
                  <li key={`${t.type}${t.id}`} className="flex items-center gap-2">
                    {TYPE_LABEL[t.type]} · {t.label} · {IMPACT_LABEL[t.kind]}
                    <button type="button" className="muted hover:text-red-600" aria-label="대상 빼기" onClick={() => setTargets(targets.filter((_, j) => j !== k))}>
                      ✕
                    </button>
                  </li>
                ))}
              </ul>
              <ObjectPicker
                projectId={projectId}
                types={IMPACT_TARGETS}
                busy={busy}
                withKind
                label="대상 추가"
                onPick={(type, oid, kind) =>
                  void traceObjects(projectId, type).then((os) => {
                    const o = os.find((x) => x.id === oid);
                    if (o && !targets.some((t) => t.type === type && t.id === oid)) setTargets([...targets, { type, id: oid, kind, label: o.label }]);
                  })
                }
              />
            </Sec>
          )}

          {d && (
            <Sec title="상태 · 승인">
              <Moves moves={d.transitions} busy={busy} onMove={(to, note) => void act(() => moveChangeRequest(d.id, to, note), "상태를 바꿨습니다.")} />
              {d.pending_approval ? (
                <div className="flex flex-wrap items-center gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs dark:border-amber-500/40 dark:bg-amber-500/10">
                  <span>
                    승인 대기 · {d.pending_approval.requested_by} 요청 · {formatDateTime(d.pending_approval.created_at)}
                  </span>
                  {d.can.approve ? (
                    <span className="ml-auto flex gap-1.5">
                      <Button className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, true), "승인했습니다. 확정된 영향이 연결되고, 수정 대상 요구사항은 새 버전 검토로 바뀌었습니다.")}>
                        승인
                      </Button>
                      <Button variant="secondary" className="px-2 py-1 text-xs" loading={busy} onClick={() => void act(() => decideApproval(d.pending_approval!.id, false), "승인 요청을 거절했습니다 (검토 상태 유지).")}>
                        거절
                      </Button>
                    </span>
                  ) : (
                    <span className="muted ml-auto">PM이 승인합니다.</span>
                  )}
                </div>
              ) : (
                d.can.request_approval && (
                  <Button className="px-2.5 py-1 text-xs" disabled={busy || proposed > 0} onClick={() => void act(() => requestCrApproval(d.id), "승인을 요청했습니다.")}>
                    승인 요청{proposed > 0 ? ` (제안 ${proposed}건 검토 필요)` : ""}
                  </Button>
                )
              )}
            </Sec>
          )}

          {d && (
            <Sec title="변경 영향" hint="사용자 지정 대상과, 추적성 연결(확정된 연결만)을 2단계까지 따라 찾은 제안입니다. 제안은 PM·PL이 확정하거나 제외해야 승인 요청을 할 수 있습니다.">
              {d.can.analyse && (
                <Button
                  variant="secondary"
                  icon="cpu"
                  className="mr-2 px-2.5 py-1 text-xs"
                  loading={busy || (!!d.ai_job && ["PENDING", "RUNNING"].includes(d.ai_job.status))}
                  onClick={() => void act(() => analyseCrWithAi(d.id), "AI 영향 분석을 시작했습니다. 끝나면 제안이 목록에 추가됩니다.")}
                >
                  AI 영향 분석
                </Button>
              )}
              {d.ai_job && (
                <p className="muted text-xs">
                  AI 분석:{" "}
                  {d.ai_job.status === "COMPLETED"
                    ? `제안 ${String(d.ai_job.result?.added ?? 0)}건 추가 (${formatDateTime(d.ai_job.created_at)})`
                    : d.ai_job.status === "FAILED"
                      ? `실패 — ${d.ai_job.error ?? d.ai_job.message ?? ""}`
                      : d.ai_job.message ?? "대기 중"}
                </p>
              )}
              {d.can.analyse && (
                <Button variant="secondary" className="px-2.5 py-1 text-xs" loading={busy} onClick={() => void act(() => analyseChangeRequest(d.id), (r) => {
                  const x = r as { added: number; updated: number; superseded: number; proposed: number };
                  return `영향 분석: 새 제안 ${x.added}건, 갱신 ${x.updated}건, 더 이상 해당 없음 ${x.superseded}건 (검토할 제안 ${x.proposed}건)`;
                })}>
                  {d.analyzed_at ? "영향 다시 분석" : "영향 분석"}
                </Button>
              )}
              {d.analyzed_at && <p className="muted text-xs">마지막 분석 {formatDateTime(d.analyzed_at)}</p>}
              {d.impacts.length === 0 ? (
                <p className="muted text-xs">지정된 대상이 없습니다.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[40rem] text-sm">
                    <thead>
                      <tr className="muted border-b border-slate-200 text-left text-xs dark:border-slate-700">
                        <th className="py-1 pr-2 font-medium">유형</th>
                        <th className="py-1 pr-2 font-medium">대상</th>
                        <th className="py-1 pr-2 font-medium">영향</th>
                        <th className="py-1 pr-2 font-medium">근거</th>
                        <th className="py-1 pr-2 font-medium">상태</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {d.impacts.map((i) => (
                        <ImpactRow key={i.id} i={i} editable={d.can.impact} busy={busy} onDecide={(st) => void act(() => decideImpact(i.id, st))} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {d.can.impact && (
                <ObjectPicker
                  projectId={projectId}
                  types={IMPACT_TARGETS}
                  busy={busy}
                  withKind
                  label="영향 대상 직접 추가"
                  onPick={(type, oid, kind) => void act(() => addImpact(d.id, { target_type: type, target_id: oid, impact_kind: kind }))}
                />
              )}
            </Sec>
          )}

          {d && (
            <Sec title="일정 영향 (모의 계산)">
              {d.schedule.available ? (
                <div className="space-y-1 text-xs">
                  <p>
                    예상 종료 {d.schedule.expected_end_before ? formatDate(d.schedule.expected_end_before) : "-"} → <b>{d.schedule.expected_end_after ? formatDate(d.schedule.expected_end_after) : "-"}</b>
                    {d.schedule.shift_days ? <span className="text-red-700 dark:text-red-400"> (+{d.schedule.shift_days}일)</span> : " (변화 없음)"}
                    {d.schedule.slip_vs_project_end ? <span className="text-red-700 dark:text-red-400"> · 프로젝트 종료일보다 {d.schedule.slip_vs_project_end}일 늦음</span> : null}
                  </p>
                  {d.schedule.moved && d.schedule.moved.length > 0 && <p className="muted">밀리는 작업: {d.schedule.moved.map((m) => `${m.title} (${m.before.slice(5)} → ${m.after.slice(5)})`).join(", ")}</p>}
                  <p className="muted">{d.schedule.note}</p>
                </div>
              ) : (
                <p className="muted text-xs">{d.schedule.reason}</p>
              )}
            </Sec>
          )}

          {d && d.follow_ups.length > 0 && (
            <Sec title="승인 후 할 일">
              <ul className="space-y-1 text-xs">
                {d.follow_ups.map((x) => (
                  <li key={`${x.type}${x.id}`}>
                    {TYPE_LABEL[x.type] ?? x.type} · {x.label} — {x.todo}
                  </li>
                ))}
              </ul>
            </Sec>
          )}
          {d && (
            <Sec title="변경 이력">
              <HistoryList rows={d.history} value={(field, v) => (v === null ? "없음" : field === "status" ? (CR_STATUS_LABEL[v as CrStatus] ?? v) : v.length > 60 ? `${v.slice(0, 60)}…` : v)} />
            </Sec>
          )}
        </div>
      )}
    </Modal>
  );
}

export function CrTable({ rows, onOpen, projectName }: { rows: ChangeRequest[]; onOpen: (id: string) => void; projectName?: (pid: string) => ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm">
        <thead>
          <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
            {projectName && <th className="py-1.5 pr-2 font-medium">프로젝트</th>}
            <th className="py-1.5 pr-2 font-medium">ID</th>
            <th className="py-1.5 pr-2 font-medium">제목</th>
            <th className="py-1.5 pr-2 font-medium">유형</th>
            <th className="py-1.5 pr-2 font-medium">요청</th>
            <th className="py-1.5 pr-2 font-medium">영향</th>
            <th className="py-1.5 font-medium">상태</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id} className="border-b border-slate-100 dark:border-slate-800">
              {projectName && <td className="py-1.5 pr-2 text-xs">{projectName(c.project_id)}</td>}
              <td className="py-1.5 pr-2 font-mono text-xs whitespace-nowrap">{c.cr_code}</td>
              <td className="py-1.5 pr-2">
                <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => onOpen(c.id)}>
                  {c.title}
                </button>
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{c.type_label}</td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">
                {c.requester_name} · {c.requested_at ? formatDate(c.requested_at) : "-"}
              </td>
              <td className={cx("py-1.5 pr-2 text-xs whitespace-nowrap", !!c.impacts?.PROPOSED && "text-amber-700 dark:text-amber-400")}>{impactSummary(c.impacts)}</td>
              <td className="py-1.5">
                <CrStatusBadge status={c.status} label={c.status_label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ProjectChangeRequestsTab({ projectId }: { projectId: string }) {
  const [status, setStatus] = useState<CrStatus | "">("");
  const [q, setQ] = useState("");
  const list = useAsync(() => listChangeRequests(projectId, { status, q }), [projectId, status, q]);
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const [open, setOpen] = useState<string | null | undefined>(undefined);
  const canCreate = can(access.data?.permissions, "cr.create");
  return (
    <Card
      title="변경 요청"
      action={
        canCreate ? (
          <Button icon="plus" className="px-3 py-1.5" onClick={() => setOpen(null)}>
            변경 요청 등록
          </Button>
        ) : undefined
      }
    >
      <div className="mb-3 flex flex-wrap gap-2">
        <select className="field w-32 py-1.5 text-sm" aria-label="상태" value={status} onChange={(e) => setStatus(e.target.value as CrStatus | "")}>
          <option value="">모든 상태</option>
          {CR_STATUSES.map((s) => (
            <option key={s} value={s}>
              {CR_STATUS_LABEL[s]}
            </option>
          ))}
        </select>
        <input className="field max-w-xs py-1.5 text-sm" placeholder="ID·제목·내용 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="검색" />
      </div>
      {list.error && <Alert>{list.error.message}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && <EmptyState icon="refresh" title="변경 요청이 없습니다" description="고객이나 팀의 변경 요청을 등록하면 CR-001부터 번호가 붙습니다." />}
      {list.data && list.data.length > 0 && <CrTable rows={list.data} onOpen={setOpen} />}
      {open !== undefined && <CrDialog projectId={projectId} id={open} canCreate={canCreate} onClose={() => setOpen(undefined)} onSaved={list.reload} />}
    </Card>
  );
}

export { CrDialog };
