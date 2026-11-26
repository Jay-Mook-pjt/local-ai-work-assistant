"use client";

import { type ReactNode, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, cx } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { LinkPanel } from "@/components/si/LinkPanel";
import { HistoryList, Moves, Sec } from "@/components/si/Requirements";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import {
  DEFECT_LABEL,
  DEFECT_STATUSES,
  DEFECT_TONE,
  LEVELS,
  LEVEL_LABEL,
  REQ_STATE_TONE,
  RESULT_LABEL,
  RESULT_TONE,
  SEVERITIES,
  SEVERITY_LABEL,
  SEVERITY_TONE,
  countsText,
  parseSteps,
  rate,
  segments,
} from "@/lib/quality";
import { PRIORITIES, PRIORITY_LABEL } from "@/lib/req";
import { can } from "@/lib/si";
import { downloadUrl, listProjectDocuments } from "@/services/knowledge";
import {
  addRunCases,
  createCase,
  createDefect,
  createRun,
  deleteCase,
  deleteDefect,
  deleteRun,
  getCase,
  getDefect,
  getQuality,
  getRun,
  listCases,
  listDefects,
  listRuns,
  moveDefect,
  moveRun,
  recordResult,
  removeRunCase,
  updateCase,
  updateDefect,
} from "@/services/quality";
import { listRequirements } from "@/services/req";
import { getAccess, listMembers } from "@/services/si";
import type { Defect, DefectStatus, ReqTestRow, RunCounts, RunStatus, Severity, TestCase, TestLevel, TestResultValue, TestRun } from "@/types/quality";
import type { Member } from "@/types/si";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const RUN_MOVE_LABEL: Record<RunStatus, string> = { PLANNED: "계획", IN_PROGRESS: "진행 중으로", DONE: "완료로" };
const RUN_STATUS_LABEL: Record<RunStatus, string> = { PLANNED: "계획", IN_PROGRESS: "진행 중", DONE: "완료" };

export function ResultBadge({ result, label }: { result: TestResultValue | null; label?: string }) {
  return <Badge className={RESULT_TONE[result ?? "NONE"]}>{label ?? (result ? RESULT_LABEL[result] : "실행 전")}</Badge>;
}

export function DefectBadge({ status, label }: { status: DefectStatus; label?: string }) {
  return <Badge className={DEFECT_TONE[status]}>{label ?? DEFECT_LABEL[status]}</Badge>;
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <Badge className={SEVERITY_TONE[severity]}>{SEVERITY_LABEL[severity]}</Badge>;
}

function RunBar({ counts }: { counts: RunCounts }) {
  const tone: Record<TestResultValue, string> = { PASS: "bg-emerald-500", FAIL: "bg-red-500", BLOCKED: "bg-amber-500", NOT_RUN: "bg-slate-300 dark:bg-slate-600" };
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800" role="img" aria-label={countsText(counts)}>
      {segments(counts).map((s) => (
        <div key={s.key} className={tone[s.key]} style={{ width: `${s.pct}%` }} />
      ))}
    </div>
  );
}

function PersonSelect({ label, members, value, name, disabled, onChange }: {
  label: string;
  members: Member[];
  value: string;
  name: string;
  disabled?: boolean;
  onChange: (value: string, name: string) => void;
}) {
  return (
    <div className="space-y-1">
      <label className="text-xs">
        <span className="muted mb-1 block">{label}</span>
        <select className="field py-1.5 text-sm" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value, name)}>
          <option value="">미지정</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name ?? m.username}
            </option>
          ))}
          <option value="__name">구성원 아님 (이름 입력)</option>
        </select>
      </label>
      {value === "__name" && (
        <input className="field py-1 text-xs" aria-label={`${label} 이름`} maxLength={200} value={name} disabled={disabled} onChange={(e) => onChange("__name", e.target.value)} />
      )}
    </div>
  );
}

const personBody = (prefix: string, value: string, name: string) => ({
  [`${prefix}_user_id`]: value && value !== "__name" ? value : null,
  [`${prefix}_name`]: value === "__name" ? name.trim() || null : null,
});

// ---- summary ---------------------------------------------------------------------------------------------------

function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: string; tone?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 px-3 py-2 dark:border-slate-700">
      <div className="muted text-xs">{label}</div>
      <div className={cx("text-xl font-semibold tabular-nums", tone)}>{value}</div>
      {hint && <div className="muted text-xs">{hint}</div>}
    </div>
  );
}

function ReqRows({ rows, empty }: { rows: ReqTestRow[]; empty: string }) {
  if (!rows.length) return <p className="muted text-xs">{empty}</p>;
  return (
    <ul className="space-y-1 text-sm">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-2">
          <Badge className={REQ_STATE_TONE[r.state]}>{r.state_label}</Badge>
          <span className="min-w-0 flex-1">
            <b className="tabular-nums">{r.req_code}</b> {r.title}
          </span>
          {r.cases.length > 0 && (
            <span className="muted text-xs">
              {r.cases.map((c) => `${c.tc_code} ${c.latest_result_label}`).join(" · ")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

function Summary({ projectId, tick, onOpenDefect }: { projectId: string; tick: number; onOpenDefect: (id: string) => void }) {
  const s = useAsync(() => getQuality(projectId), [projectId, tick]);
  if (s.error) return <Alert>{s.error.message}</Alert>;
  if (!s.data) return <Loading />;
  const d = s.data;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="테스트 커버리지" value={rate(d.requirements.coverage)} hint={`요구사항 ${d.requirements.with_test}/${d.requirements.counted}건에 검증 테스트`} />
        <Stat label="테스트 통과" value={rate(d.requirements.pass_rate)} hint={`요구사항 ${d.requirements.passed}/${d.requirements.counted}건 최근 결과 통과`} />
        <Stat
          label="테스트 케이스"
          value={d.cases.active}
          hint={`통과 ${d.cases.by_latest.PASS} · 실패 ${d.cases.by_latest.FAIL} · 차단 ${d.cases.by_latest.BLOCKED} · 실행 전 ${d.cases.by_latest.NONE}`}
        />
        <Stat
          label="미해결 결함"
          value={d.defects.open}
          tone={d.defects.open_by_severity.CRITICAL ? "text-red-700 dark:text-red-400" : undefined}
          hint={SEVERITIES.filter((x) => d.defects.open_by_severity[x]).map((x) => `${SEVERITY_LABEL[x]} ${d.defects.open_by_severity[x]}`).join(" · ") || "없음"}
        />
      </div>
      <p className="muted text-xs">{d.note}</p>
      {d.regressions.length > 0 && (
        <Card title="검증 완료 후 실패한 요구사항">
          <ReqRows rows={d.regressions} empty="" />
          <p className="muted mt-2 text-xs">검증 완료로 바꾼 뒤 검증 테스트가 다시 실패했습니다. 요구사항 상태는 그대로이며, 되돌릴지는 PM이 판단합니다.</p>
        </Card>
      )}
      {d.ready_to_verify.length > 0 && (
        <Card title="검증 완료로 바꿀 수 있는 요구사항">
          <ReqRows rows={d.ready_to_verify} empty="" />
          <p className="muted mt-2 text-xs">구현 완료 상태이고 검증 테스트가 통과했습니다. 요구사항 화면에서 사람이 ‘검증 완료’로 바꿉니다.</p>
        </Card>
      )}
      <Card title={`미검증 요구사항 (${d.unverified.length})`}>
        <ReqRows rows={d.unverified} empty="승인 이후 상태의 요구사항이 모두 최근 테스트를 통과했습니다." />
      </Card>
      {d.runs.length > 0 && (
        <Card title="차수별 진행">
          <ul className="space-y-2 text-sm">
            {d.runs.map((r) => (
              <li key={r.id} className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <b>{r.name}</b>
                  <span className="muted text-xs">
                    {r.status_label} · 수행 {rate(r.executed_rate)} · {countsText(r.counts)}
                  </span>
                </div>
                <RunBar counts={r.counts} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {(d.repeated_fail_cases.length > 0 || d.defects.reopened.length > 0) && (
        <Card title="반복 결함">
          {d.repeated_fail_cases.length > 0 && (
            <ul className="mb-2 space-y-1 text-sm">
              {d.repeated_fail_cases.map((c) => (
                <li key={c.id} className="flex flex-wrap items-center gap-2">
                  <Badge className={RESULT_TONE.FAIL}>실패 {c.fail_count}회</Badge>
                  <span className="min-w-0 flex-1">
                    <b>{c.tc_code}</b> {c.title}
                  </span>
                  <ResultBadge result={c.latest_result} label={`최근 ${c.latest_result ? RESULT_LABEL[c.latest_result] : "실행 전"}`} />
                </li>
              ))}
            </ul>
          )}
          {d.defects.reopened.length > 0 && (
            <ul className="space-y-1 text-sm">
              {d.defects.reopened.map((x) => (
                <li key={x.id} className="flex flex-wrap items-center gap-2">
                  <Badge className={DEFECT_TONE.REOPENED}>재발생 {x.reopen_count}회</Badge>
                  <button type="button" className="min-w-0 flex-1 text-left hover:text-indigo-600" onClick={() => onOpenDefect(x.id)}>
                    <b>{x.df_code}</b> {x.title}
                  </button>
                  <DefectBadge status={x.status} label={x.status_label} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}

// ---- test cases --------------------------------------------------------------------------------------------------

interface CaseForm {
  title: string;
  test_level: TestLevel;
  priority: "HIGH" | "MEDIUM" | "LOW";
  precondition: string;
  steps: string;
  expected: string;
  owner: string;
  owner_name: string;
  requirement_ids: string[];
}

const caseForm = (c?: TestCase | null): CaseForm => ({
  title: c?.title ?? "",
  test_level: c?.test_level ?? "SYSTEM",
  priority: c?.priority ?? "MEDIUM",
  precondition: c?.precondition ?? "",
  steps: (c?.steps ?? []).join("\n"),
  expected: c?.expected ?? "",
  owner: c?.owner_user_id ?? (c?.owner_name ? "__name" : ""),
  owner_name: c?.owner_name ?? "",
  requirement_ids: [],
});

function CaseDialog({ projectId, id, members, canCreate, onClose, onSaved }: {
  projectId: string;
  id: string | null;
  members: Member[];
  canCreate: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [tick, setTick] = useState(0);
  const detail = useAsync(() => (id ? getCase(id) : Promise.resolve(null)), [id, tick]);
  const reqs = useAsync(() => (id ? Promise.resolve([]) : listRequirements(projectId)), [projectId, id]);
  const c = detail.data;
  const [f, setF] = useState<CaseForm | null>(id ? null : caseForm());
  const form = f ?? (c ? caseForm(c) : null);
  const set = <K extends keyof CaseForm>(k: K, v: CaseForm[K]) => setF((o) => ({ ...(o ?? caseForm(c)), [k]: v }));
  const editable = id ? !!c?.can.edit : canCreate;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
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
    }
  };
  const body = (x: CaseForm) => ({
    title: x.title.trim(),
    test_level: x.test_level,
    priority: x.priority,
    precondition: x.precondition.trim() || null,
    steps: parseSteps(x.steps),
    expected: x.expected.trim(),
    ...personBody("owner", x.owner, x.owner_name),
  });
  const save = () => {
    if (!form || !form.title.trim()) return setError("테스트 케이스 이름을 입력하세요.");
    if (!id) return void act(() => createCase(projectId, { ...body(form), requirement_ids: form.requirement_ids }), undefined, true);
    const b = body(form);
    const o = body(caseForm(c));
    const diff = Object.fromEntries(Object.entries(b).filter(([k, v]) => JSON.stringify(o[k as keyof typeof o]) !== JSON.stringify(v)));
    if (!Object.keys(diff).length) return onClose();
    void act(() => updateCase(id, diff), "저장했습니다.");
  };
  const counted = (reqs.data ?? []).filter((r) => r.status !== "REJECTED");
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={c ? `${c.tc_code} ${c.title}` : "테스트 케이스 등록"}
      footer={
        <>
          {c?.can.delete && (
            <Button variant="ghost" className="mr-auto text-red-600" disabled={busy} onClick={() => void act(() => deleteCase(c.id), undefined, true)}>
              삭제
            </Button>
          )}
          {c?.can.edit && (
            <Button
              variant="ghost"
              className={c.can.delete ? "" : "mr-auto"}
              disabled={busy}
              onClick={() => void act(() => updateCase(c.id, { status: c.status === "ACTIVE" ? "DEPRECATED" : "ACTIVE" }), c.status === "ACTIVE" ? "사용 안 함으로 바꿨습니다." : "다시 사용합니다.")}
            >
              {c.status === "ACTIVE" ? "사용 안 함" : "다시 사용"}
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
          {c && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <ResultBadge result={c.latest_result} label={c.latest_result ? `최근 ${c.latest_result_label}` : "실행 전"} />
              {c.latest_run && <span className="muted text-xs">{c.latest_run} · {formatDateTime(c.latest_at ?? "")}</span>}
              {c.status === "DEPRECATED" && <Badge className="bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">사용 안 함</Badge>}
            </div>
          )}
          <label className="block text-xs">
            <span className="muted mb-1 block">케이스 이름</span>
            <input className="field py-1.5 text-sm" maxLength={300} value={form.title} disabled={!editable} onChange={(e) => set("title", e.target.value)} />
          </label>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs">
              <span className="muted mb-1 block">테스트 단계</span>
              <select className="field py-1.5 text-sm" value={form.test_level} disabled={!editable} onChange={(e) => set("test_level", e.target.value as TestLevel)}>
                {LEVELS.map((l) => (
                  <option key={l} value={l}>
                    {LEVEL_LABEL[l]}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">우선순위</span>
              <select className="field py-1.5 text-sm" value={form.priority} disabled={!editable} onChange={(e) => set("priority", e.target.value as CaseForm["priority"])}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </select>
            </label>
            <PersonSelect label="담당자" members={members} value={form.owner} name={form.owner_name} disabled={!editable} onChange={(v, n) => setF((o) => ({ ...(o ?? caseForm(c)), owner: v, owner_name: n }))} />
          </div>
          <label className="block text-xs">
            <span className="muted mb-1 block">사전 조건</span>
            <textarea className="field min-h-12 text-sm" maxLength={5000} value={form.precondition} disabled={!editable} onChange={(e) => set("precondition", e.target.value)} />
          </label>
          <label className="block text-xs">
            <span className="muted mb-1 block">수행 절차 (한 줄에 하나)</span>
            <textarea className="field min-h-20 text-sm" value={form.steps} disabled={!editable} onChange={(e) => set("steps", e.target.value)} />
          </label>
          <label className="block text-xs">
            <span className="muted mb-1 block">기대 결과</span>
            <textarea className="field min-h-12 text-sm" maxLength={5000} value={form.expected} disabled={!editable} onChange={(e) => set("expected", e.target.value)} />
          </label>
          {!id && (
            <Sec title="검증할 요구사항" hint="고른 요구사항과 ‘검증’ 추적성 연결이 만들어집니다. 나중에 추적성 연결에서 바꿀 수 있습니다.">
              {reqs.loading && <Loading />}
              {counted.length === 0 && !reqs.loading && <p className="muted text-xs">요구사항이 없습니다.</p>}
              <div className="max-h-40 space-y-1 overflow-y-auto text-sm">
                {counted.map((r) => (
                  <label key={r.id} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={form.requirement_ids.includes(r.id)}
                      onChange={(e) => set("requirement_ids", e.target.checked ? [...form.requirement_ids, r.id] : form.requirement_ids.filter((x) => x !== r.id))}
                    />
                    <b className="tabular-nums">{r.req_code}</b> <span className="min-w-0 flex-1 truncate">{r.title}</span>
                    <span className="muted text-xs">{r.status_label}</span>
                  </label>
                ))}
              </div>
            </Sec>
          )}
          {c && (
            <Sec title="수행 이력" hint="모든 차수·회차의 결과입니다. 다시 수행해도 이전 결과는 지워지지 않습니다.">
              {c.executions.length === 0 && <p className="muted text-xs">아직 수행하지 않았습니다.</p>}
              <ul className="max-h-44 space-y-1 overflow-y-auto text-xs">
                {c.executions.map((x) => (
                  <li key={x.id} className="flex flex-wrap items-center gap-2">
                    <span className="muted w-28 shrink-0 tabular-nums">{formatDateTime(x.executed_at ?? "")}</span>
                    <ResultBadge result={x.result} label={x.result_label} />
                    <span>
                      {x.run_name} {x.attempt}회차
                    </span>
                    {x.note && <span className="muted min-w-0 flex-1">“{x.note}”</span>}
                    <span className="muted">{x.executed_by}</span>
                  </li>
                ))}
              </ul>
            </Sec>
          )}
          {c && (
            <Sec title="추적성 연결" hint="이 케이스가 검증하는 요구사항, 변경 요청 등을 연결합니다.">
              <LinkPanel projectId={projectId} type="TEST_CASE" id={c.id} canCreate={c.can.edit} />
            </Sec>
          )}
          {c && (
            <Sec title="변경 이력">
              <HistoryList rows={c.history} value={(field, v) => (v === null ? "없음" : field === "status" ? ({ ACTIVE: "사용", DEPRECATED: "사용 안 함" }[v] ?? v) : field === "test_level" ? (LEVEL_LABEL[v as TestLevel] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v)} />
            </Sec>
          )}
        </div>
      )}
    </Modal>
  );
}

function CasesPanel({ projectId, members, manage, tick, onChanged }: { projectId: string; members: Member[]; manage: boolean; tick: number; onChanged: () => void }) {
  const [q, setQ] = useState("");
  const list = useAsync(() => listCases(projectId, q), [projectId, q, tick]);
  const [open, setOpen] = useState<{ id: string | null } | null>(null);
  return (
    <Card
      title="테스트 케이스"
      action={
        manage ? (
          <Button icon="plus" className="px-3 py-1.5" onClick={() => setOpen({ id: null })}>
            케이스 등록
          </Button>
        ) : undefined
      }
    >
      <input className="field mb-3 max-w-xs py-1.5 text-sm" placeholder="번호·이름 검색" value={q} onChange={(e) => setQ(e.target.value)} aria-label="케이스 검색" />
      {list.error && <Alert>{list.error.message}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && <EmptyState icon="check" title="테스트 케이스가 없습니다" description="요구사항을 검증할 테스트 케이스를 등록하고 차수에 넣어 수행하세요." />}
      {list.data && list.data.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[44rem] text-sm">
            <thead>
              <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
                <th className="py-1.5 pr-2 font-medium">번호</th>
                <th className="py-1.5 pr-2 font-medium">케이스</th>
                <th className="py-1.5 pr-2 font-medium">단계</th>
                <th className="py-1.5 pr-2 font-medium">검증 요구사항</th>
                <th className="py-1.5 pr-2 font-medium">담당</th>
                <th className="py-1.5 font-medium">최근 결과</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((c) => (
                <tr key={c.id} className={cx("border-b border-slate-100 dark:border-slate-800", c.status === "DEPRECATED" && "opacity-60")}>
                  <td className="py-1.5 pr-2 text-xs tabular-nums whitespace-nowrap">{c.tc_code}</td>
                  <td className="py-1.5 pr-2">
                    <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => setOpen({ id: c.id })}>
                      {c.title}
                    </button>
                    {c.status === "DEPRECATED" && <span className="muted text-xs"> · 사용 안 함</span>}
                  </td>
                  <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{c.test_level_label}</td>
                  <td className="py-1.5 pr-2 text-xs">{c.requirements.map((r) => r.req_code).join(", ") || <span className="muted">-</span>}</td>
                  <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{c.owner ?? <span className="muted">-</span>}</td>
                  <td className="py-1.5 whitespace-nowrap">
                    <ResultBadge result={c.latest_result} label={c.latest_result_label} />
                    {c.latest_run && <span className="muted ml-1 text-xs">{c.latest_run}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <CaseDialog projectId={projectId} id={open.id} members={members} canCreate={manage} onClose={() => setOpen(null)} onSaved={() => (list.reload(), onChanged())} />}
    </Card>
  );
}

// ---- runs ----------------------------------------------------------------------------------------------------------

function RecordControls({ disabled, onRecord, docs }: {
  disabled: boolean;
  docs: { id: string; label: string }[];
  onRecord: (result: "PASS" | "FAIL" | "BLOCKED", note: string, evidence: string | null) => void;
}) {
  const [pending, setPending] = useState<"FAIL" | "BLOCKED" | "PASS" | null>(null);
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState("");
  const done = (r: "PASS" | "FAIL" | "BLOCKED") => {
    onRecord(r, note.trim(), evidence || null);
    setPending(null);
    setNote("");
    setEvidence("");
  };
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap gap-1">
        <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={disabled} onClick={() => setPending("PASS")}>
          통과
        </Button>
        <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={disabled} onClick={() => setPending("FAIL")}>
          실패
        </Button>
        <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={disabled} onClick={() => setPending("BLOCKED")}>
          차단
        </Button>
      </div>
      {pending && (
        <div className="flex flex-wrap items-center gap-1.5 rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
          <input
            className="field min-w-40 flex-1 py-1 text-xs"
            placeholder={pending === "PASS" ? "메모 (선택)" : `${RESULT_LABEL[pending]} 내용 (필수)`}
            maxLength={5000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            aria-label="결과 메모"
          />
          {docs.length > 0 && (
            <select className="field w-44 py-1 text-xs" value={evidence} onChange={(e) => setEvidence(e.target.value)} aria-label="증적 문서">
              <option value="">증적 문서 없음</option>
              {docs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          )}
          <Button className="px-2 py-0.5 text-xs" disabled={disabled || (pending !== "PASS" && !note.trim())} onClick={() => done(pending)}>
            {RESULT_LABEL[pending]} 기록
          </Button>
          <Button variant="ghost" className="px-2 py-0.5 text-xs" onClick={() => setPending(null)}>
            취소
          </Button>
        </div>
      )}
    </div>
  );
}

function RunDialog({ projectId, id, members, canCreate, onClose, onSaved, onDefect }: {
  projectId: string;
  id: string | null;
  members: Member[];
  canCreate: boolean;
  onClose: () => void;
  onSaved: () => void;
  onDefect: (preset: { found_in_result_id: string; title: string }) => void;
}) {
  const [tick, setTick] = useState(0);
  const [runId, setRunId] = useState<string | null>(id);
  const detail = useAsync(() => (runId ? getRun(runId) : Promise.resolve(null)), [runId, tick]);
  const cases = useAsync(() => listCases(projectId), [projectId]);
  const docs = useAsync(() => listProjectDocuments(projectId), [projectId]);
  const r = detail.data;
  const [name, setName] = useState("");
  const [level, setLevel] = useState<TestLevel>("SYSTEM");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [owner, setOwner] = useState({ v: "", n: "" });
  const [pick, setPick] = useState<string[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>, msg?: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await fn();
      setTick((n) => n + 1);
      onSaved();
      if (msg) setNotice(msg);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const active = (cases.data ?? []).filter((c) => c.status === "ACTIVE");
  const inRun = new Set(r?.items.map((i) => i.case.id) ?? []);
  const addable = active.filter((c) => !inRun.has(c.id));
  const docOptions = (docs.data ?? []).map((d) => ({ id: d.id, label: d.title || d.original_filename }));
  const create = () => {
    if (!name.trim()) return setError("차수 이름을 입력하세요.");
    void act(async () => {
      const made = await createRun(projectId, { name: name.trim(), test_level: level, planned_start: start || null, planned_end: end || null, case_ids: pick, ...personBody("owner", owner.v, owner.n) });
      setRunId(made.id);
      setPick([]);
    }, "차수를 만들었습니다.");
  };
  const caseChecklist = (list: TestCase[]) => (
    <div className="max-h-44 space-y-1 overflow-y-auto text-sm">
      {list.length === 0 && <p className="muted text-xs">넣을 수 있는 테스트 케이스가 없습니다.</p>}
      {list.map((c) => (
        <label key={c.id} className="flex items-center gap-2">
          <input type="checkbox" checked={pick.includes(c.id)} onChange={(e) => setPick((p) => (e.target.checked ? [...p, c.id] : p.filter((x) => x !== c.id)))} />
          <b className="tabular-nums">{c.tc_code}</b> <span className="min-w-0 flex-1 truncate">{c.title}</span>
          <span className="muted text-xs">{c.test_level_label}</span>
        </label>
      ))}
    </div>
  );
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={r ? r.name : "테스트 차수 만들기"}
      footer={
        <>
          {r?.can.delete && (
            <Button variant="ghost" className="mr-auto text-red-600" disabled={busy} onClick={() => void act(async () => (await deleteRun(r.id), onClose()))}>
              삭제
            </Button>
          )}
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            닫기
          </Button>
          {!runId && canCreate && (
            <Button onClick={create} loading={busy}>
              만들기
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-4">
        {detail.error && <Alert>{detail.error.message}</Alert>}
        {error && <Alert>{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}
        {!runId && (
          <>
            <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
              <label className="text-xs">
                <span className="muted mb-1 block">차수 이름</span>
                <input className="field py-1.5 text-sm" maxLength={200} placeholder="예: 통합테스트 1차" value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <label className="text-xs">
                <span className="muted mb-1 block">테스트 단계</span>
                <select className="field py-1.5 text-sm" value={level} onChange={(e) => setLevel(e.target.value as TestLevel)}>
                  {LEVELS.map((l) => (
                    <option key={l} value={l}>
                      {LEVEL_LABEL[l]}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="text-xs">
                <span className="muted mb-1 block">시작 예정</span>
                <input type="date" className="field py-1.5 text-sm" value={start} onChange={(e) => setStart(e.target.value)} />
              </label>
              <label className="text-xs">
                <span className="muted mb-1 block">종료 예정</span>
                <input type="date" className="field py-1.5 text-sm" value={end} onChange={(e) => setEnd(e.target.value)} />
              </label>
              <PersonSelect label="담당자" members={members} value={owner.v} name={owner.n} onChange={(v, n) => setOwner({ v, n })} />
            </div>
            <Sec title="수행할 테스트 케이스">{caseChecklist(active)}</Sec>
          </>
        )}
        {runId && !r && <Loading />}
        {r && (
          <>
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{r.status_label}</Badge>
                <span className="muted text-xs">
                  {r.test_level_label}
                  {(r.planned_start || r.planned_end) && ` · ${r.planned_start ? formatDate(r.planned_start) : "?"} ~ ${r.planned_end ? formatDate(r.planned_end) : "?"}`}
                  {r.owner && ` · ${r.owner}`} · 수행 {rate(r.executed_rate)} · {countsText(r.counts)}
                </span>
                {r.can.transitions.map((to) => (
                  <Button key={to} variant="secondary" className="px-2 py-0.5 text-xs" disabled={busy} onClick={() => void act(() => moveRun(r.id, to), "차수 상태를 바꿨습니다.")}>
                    → {RUN_MOVE_LABEL[to]}
                  </Button>
                ))}
              </div>
              <RunBar counts={r.counts} />
              {r.status === "DONE" && <p className="muted text-xs">완료된 차수입니다. 결과를 더 기록하려면 진행 중으로 바꾸세요.</p>}
            </div>
            <div className="space-y-2">
              {r.items.length === 0 && <p className="muted text-sm">이 차수에 테스트 케이스가 없습니다.</p>}
              {r.items.map((it) => {
                const fail = it.latest.result === "FAIL" && it.latest.executed_at;
                return (
                  <div key={it.case.id} className="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <b className="tabular-nums">{it.case.tc_code}</b>
                      <span className="min-w-0 flex-1">{it.case.title}</span>
                      <ResultBadge result={it.latest.result} label={`${it.latest.result_label}${it.latest.executed_at ? ` (${it.latest.attempt}회차)` : ""}`} />
                      {it.attempts.filter((a) => a.executed_at).length > 1 && (
                        <button type="button" className="text-xs text-indigo-600 hover:underline dark:text-indigo-400" onClick={() => setExpanded(expanded === it.case.id ? null : it.case.id)}>
                          이력 {it.attempts.filter((a) => a.executed_at).length}회
                        </button>
                      )}
                      {r.can.edit && !it.latest.executed_at && it.attempts.length === 1 && (
                        <button type="button" className="muted text-xs hover:text-red-600" disabled={busy} onClick={() => void act(() => removeRunCase(r.id, it.case.id), "차수에서 뺐습니다.")}>
                          빼기
                        </button>
                      )}
                    </div>
                    {it.latest.executed_at && (
                      <p className="muted mt-1 text-xs">
                        {formatDateTime(it.latest.executed_at)} {it.latest.executed_by}
                        {it.latest.note && ` · “${it.latest.note}”`}
                        {it.latest.evidence_document_id && (
                          <>
                            {" · 증적 "}
                            <a href={downloadUrl(it.latest.evidence_document_id)} className="text-indigo-600 hover:underline dark:text-indigo-400">
                              {it.latest.evidence_filename ?? "문서"}
                            </a>
                          </>
                        )}
                      </p>
                    )}
                    {it.latest.defects.length > 0 && (
                      <p className="mt-1 flex flex-wrap gap-1.5 text-xs">
                        {it.latest.defects.map((d) => (
                          <span key={d.id} className="inline-flex items-center gap-1">
                            <b>{d.df_code}</b> {d.title} <DefectBadge status={d.status} label={d.status_label} />
                          </span>
                        ))}
                      </p>
                    )}
                    {expanded === it.case.id && (
                      <ul className="mt-1 space-y-0.5 border-t border-slate-100 pt-1 text-xs dark:border-slate-800">
                        {it.attempts
                          .filter((a) => a.executed_at)
                          .map((a) => (
                            <li key={a.id} className="flex flex-wrap gap-2">
                              <span className="w-14">{a.attempt}회차</span>
                              <ResultBadge result={a.result} label={a.result_label} />
                              <span className="muted">
                                {formatDateTime(a.executed_at ?? "")} {a.executed_by}
                                {a.note && ` · “${a.note}”`}
                              </span>
                            </li>
                          ))}
                      </ul>
                    )}
                    <div className="mt-1.5 flex flex-wrap items-start gap-2">
                      {r.can.record && !it.case.deleted && (
                        <RecordControls
                          disabled={busy}
                          docs={docOptions}
                          onRecord={(result, note, evidence) =>
                            void act(() => recordResult(r.id, { test_case_id: it.case.id, result, note: note || null, evidence_document_id: evidence }), `${it.case.tc_code} 결과(${RESULT_LABEL[result]})를 기록했습니다.`)
                          }
                        />
                      )}
                      {fail && r.can.record && (
                        <Button variant="ghost" className="px-2 py-0.5 text-xs" onClick={() => onDefect({ found_in_result_id: it.latest.id, title: `${it.case.title} 실패` })}>
                          결함 등록
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            {r.can.edit && r.status !== "DONE" && addable.length > 0 && (
              <Sec title="케이스 추가">
                {caseChecklist(addable)}
                <Button variant="secondary" className="px-2.5 py-1 text-xs" disabled={busy || !pick.length} onClick={() => void act(async () => (await addRunCases(r.id, pick), setPick([])), "케이스를 추가했습니다.")}>
                  {pick.length}개 추가
                </Button>
              </Sec>
            )}
            <Sec title="변경 이력">
              <HistoryList rows={r.history} value={(field, v) => (v === null ? "없음" : field === "status" ? (RUN_STATUS_LABEL[v as RunStatus] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v)} />
            </Sec>
          </>
        )}
      </div>
    </Modal>
  );
}

function RunsPanel({ projectId, members, manage, tick, onChanged, onDefect }: {
  projectId: string;
  members: Member[];
  manage: boolean;
  tick: number;
  onChanged: () => void;
  onDefect: (preset: { found_in_result_id: string; title: string }) => void;
}) {
  const list = useAsync(() => listRuns(projectId), [projectId, tick]);
  const [open, setOpen] = useState<{ id: string | null } | null>(null);
  return (
    <Card
      title="테스트 차수"
      action={
        manage ? (
          <Button icon="plus" className="px-3 py-1.5" onClick={() => setOpen({ id: null })}>
            차수 만들기
          </Button>
        ) : undefined
      }
    >
      {list.error && <Alert>{list.error.message}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && <EmptyState icon="tasks" title="테스트 차수가 없습니다" description="단위·통합·시스템·인수 테스트 차수를 만들고 케이스별 결과를 기록하세요." />}
      <ul className="space-y-2">
        {list.data?.map((r: TestRun) => (
          <li key={r.id}>
            <button type="button" className="w-full space-y-1 rounded-lg border border-slate-200 p-2 text-left hover:border-indigo-300 dark:border-slate-700" onClick={() => setOpen({ id: r.id })}>
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <b>{r.name}</b>
                <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{r.status_label}</Badge>
                <span className="muted text-xs">
                  {r.test_level_label}
                  {r.planned_start && ` · ${formatDate(r.planned_start)}~${r.planned_end ? formatDate(r.planned_end) : ""}`} · 수행 {rate(r.executed_rate)} · {countsText(r.counts)}
                </span>
              </div>
              <RunBar counts={r.counts} />
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <RunDialog
          projectId={projectId}
          id={open.id}
          members={members}
          canCreate={manage}
          onClose={() => setOpen(null)}
          onSaved={() => (list.reload(), onChanged())}
          onDefect={(p) => (setOpen(null), onDefect(p))}
        />
      )}
    </Card>
  );
}

// ---- defects ---------------------------------------------------------------------------------------------------------

interface DefectForm {
  title: string;
  description: string;
  steps_to_reproduce: string;
  severity: Severity;
  priority: "HIGH" | "MEDIUM" | "LOW";
  assignee: string;
  assignee_name: string;
}

const defectForm = (d?: Defect | null, title = ""): DefectForm => ({
  title: d?.title ?? title,
  description: d?.description ?? "",
  steps_to_reproduce: d?.steps_to_reproduce ?? "",
  severity: d?.severity ?? "MAJOR",
  priority: d?.priority ?? "MEDIUM",
  assignee: d?.assignee_user_id ?? (d?.assignee_name ? "__name" : ""),
  assignee_name: d?.assignee_name ?? "",
});

export function DefectDialog({ projectId, id, preset, members, canCreate, onClose, onSaved }: {
  projectId: string;
  id: string | null;
  preset?: { found_in_result_id: string; title: string };
  members: Member[];
  canCreate: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [tick, setTick] = useState(0);
  const detail = useAsync(() => (id ? getDefect(id) : Promise.resolve(null)), [id, tick]);
  const d = detail.data;
  const [f, setF] = useState<DefectForm | null>(id ? null : defectForm(null, preset?.title));
  const form = f ?? (d ? defectForm(d) : null);
  const set = <K extends keyof DefectForm>(k: K, v: DefectForm[K]) => setF((o) => ({ ...(o ?? defectForm(d)), [k]: v }));
  const editable = id ? !!d?.can.edit : canCreate;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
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
    }
  };
  const body = (x: DefectForm) => ({
    title: x.title.trim(),
    description: x.description.trim(),
    steps_to_reproduce: x.steps_to_reproduce.trim() || null,
    severity: x.severity,
    priority: x.priority,
    ...personBody("assignee", x.assignee, x.assignee_name),
  });
  const save = () => {
    if (!form || !form.title.trim()) return setError("결함 제목을 입력하세요.");
    if (!id) return void act(() => createDefect(projectId, { ...body(form), found_in_result_id: preset?.found_in_result_id ?? null }), undefined, true);
    const b = body(form);
    const o = body(defectForm(d));
    const diff = Object.fromEntries(Object.entries(b).filter(([k, v]) => o[k as keyof typeof o] !== v));
    if (!Object.keys(diff).length) return onClose();
    void act(() => updateDefect(id, diff), "저장했습니다.");
  };
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={d ? `${d.df_code} ${d.title}` : "결함 등록"}
      footer={
        <>
          {d?.can.delete && (
            <Button variant="ghost" className="mr-auto text-red-600" disabled={busy} onClick={() => void act(() => deleteDefect(d.id), undefined, true)}>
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
              <DefectBadge status={d.status} label={d.status_label} />
              <SeverityBadge severity={d.severity} />
              {d.reopen_count > 0 && <span className="text-xs font-medium text-red-700 dark:text-red-400">재발생 {d.reopen_count}회</span>}
              <span className="muted text-xs">
                {d.created_by} 등록 · {formatDateTime(d.created_at)}
              </span>
            </div>
          )}
          {(d?.found_in || preset) && (
            <p className="muted text-xs">
              발견: {d?.found_in ? `${d.found_in.tc_code} ${d.found_in.case_title} · ${d.found_in.run_name} ${d.found_in.attempt}회차 ${RESULT_LABEL[d.found_in.result]}` : "선택한 테스트 결과(실패)"}
            </p>
          )}
          <label className="block text-xs">
            <span className="muted mb-1 block">제목</span>
            <input className="field py-1.5 text-sm" maxLength={300} value={form.title} disabled={!editable} onChange={(e) => set("title", e.target.value)} />
          </label>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs">
              <span className="muted mb-1 block">심각도</span>
              <select className="field py-1.5 text-sm" value={form.severity} disabled={!editable} onChange={(e) => set("severity", e.target.value as Severity)}>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {SEVERITY_LABEL[s]}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs">
              <span className="muted mb-1 block">우선순위</span>
              <select className="field py-1.5 text-sm" value={form.priority} disabled={!editable} onChange={(e) => set("priority", e.target.value as DefectForm["priority"])}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </select>
            </label>
            <PersonSelect
              label="조치 담당자"
              members={members}
              value={form.assignee}
              name={form.assignee_name}
              disabled={!editable}
              onChange={(v, n) => setF((o) => ({ ...(o ?? defectForm(d)), assignee: v, assignee_name: n }))}
            />
          </div>
          <label className="block text-xs">
            <span className="muted mb-1 block">내용</span>
            <textarea className="field min-h-16 text-sm" maxLength={10000} value={form.description} disabled={!editable} onChange={(e) => set("description", e.target.value)} />
          </label>
          <label className="block text-xs">
            <span className="muted mb-1 block">재현 절차</span>
            <textarea className="field min-h-14 text-sm" maxLength={10000} value={form.steps_to_reproduce} disabled={!editable} onChange={(e) => set("steps_to_reproduce", e.target.value)} />
          </label>
          {d?.resolution && (
            <p className="text-xs">
              <span className="muted">조치 내용: </span>
              {d.resolution}
            </p>
          )}
          {d && (
            <Sec title="상태" hint="접수·확인·종료·재발생은 PM·PL·테스트 담당이, 조치 시작·조치 완료는 담당자도 할 수 있습니다.">
              <Moves moves={d.transitions} busy={busy} onMove={(to, n) => void act(() => moveDefect(d.id, to as DefectStatus, n), "상태를 바꿨습니다.")} />
              {d.transitions.length === 0 && <p className="muted text-xs">바꿀 수 있는 상태가 없습니다.</p>}
            </Sec>
          )}
          {d && (
            <Sec title="추적성 연결" hint="관련 요구사항·변경 요청 등을 연결합니다. 발견한 테스트 결과와의 연결은 자동으로 표시됩니다.">
              <LinkPanel projectId={projectId} type="DEFECT" id={d.id} canCreate />
            </Sec>
          )}
          {d && (
            <Sec title="변경 이력">
              <HistoryList rows={d.history} value={(field, v) => (v === null ? "없음" : field === "status" ? (DEFECT_LABEL[v as DefectStatus] ?? v) : field.endsWith("_at") ? v.slice(0, 10) : v)} />
            </Sec>
          )}
        </div>
      )}
    </Modal>
  );
}

export function DefectTable({ rows, onOpen, projectName }: { rows: Defect[]; onOpen: (d: Defect) => void; projectName?: (pid: string) => ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[44rem] text-sm">
        <thead>
          <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
            {projectName && <th className="py-1.5 pr-2 font-medium">프로젝트</th>}
            <th className="py-1.5 pr-2 font-medium">번호</th>
            <th className="py-1.5 pr-2 font-medium">결함</th>
            <th className="py-1.5 pr-2 font-medium">심각도</th>
            <th className="py-1.5 pr-2 font-medium">발견</th>
            <th className="py-1.5 pr-2 font-medium">담당</th>
            <th className="py-1.5 font-medium">상태</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((d) => (
            <tr key={d.id} className="border-b border-slate-100 dark:border-slate-800">
              {projectName && <td className="py-1.5 pr-2 text-xs">{projectName(d.project_id)}</td>}
              <td className="py-1.5 pr-2 text-xs tabular-nums whitespace-nowrap">{d.df_code}</td>
              <td className="py-1.5 pr-2">
                <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => onOpen(d)}>
                  {d.title}
                </button>
                {d.reopen_count > 0 && <span className="text-xs text-red-700 dark:text-red-400"> · 재발생 {d.reopen_count}</span>}
              </td>
              <td className="py-1.5 pr-2">
                <SeverityBadge severity={d.severity} />
              </td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{d.found_in ? `${d.found_in.tc_code} · ${d.found_in.run_name}` : <span className="muted">-</span>}</td>
              <td className="py-1.5 pr-2 text-xs whitespace-nowrap">{d.assignee ?? <span className="muted">-</span>}</td>
              <td className="py-1.5">
                <DefectBadge status={d.status} label={d.status_label} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DefectsPanel({ projectId, record, tick, onOpen, onNew }: { projectId: string; record: boolean; tick: number; onOpen: (id: string) => void; onNew: () => void }) {
  const [status, setStatus] = useState<DefectStatus | "">("");
  const [openOnly, setOpenOnly] = useState(true);
  const list = useAsync(() => listDefects(projectId, { status, open_only: openOnly && !status }), [projectId, status, openOnly, tick]);
  return (
    <Card
      title="결함"
      action={
        record ? (
          <Button icon="plus" className="px-3 py-1.5" onClick={onNew}>
            결함 등록
          </Button>
        ) : undefined
      }
    >
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <select className="field w-32 py-1.5 text-sm" aria-label="결함 상태" value={status} onChange={(e) => setStatus(e.target.value as DefectStatus | "")}>
          <option value="">모든 상태</option>
          {DEFECT_STATUSES.map((s) => (
            <option key={s} value={s}>
              {DEFECT_LABEL[s]}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={openOnly && !status} disabled={!!status} onChange={(e) => setOpenOnly(e.target.checked)} /> 미해결만
        </label>
      </div>
      {list.error && <Alert>{list.error.message}</Alert>}
      {list.loading && !list.data && <Loading />}
      {list.data && list.data.length === 0 && <EmptyState icon="alert" title="결함이 없습니다" description="테스트에서 실패한 결과에서 바로 결함을 등록할 수 있습니다." />}
      {list.data && list.data.length > 0 && <DefectTable rows={list.data} onOpen={(d) => onOpen(d.id)} />}
    </Card>
  );
}

// ---- tab -------------------------------------------------------------------------------------------------------------

type Sub = "summary" | "cases" | "runs" | "defects";
const SUBS: { id: Sub; label: string }[] = [
  { id: "summary", label: "현황" },
  { id: "cases", label: "테스트 케이스" },
  { id: "runs", label: "테스트 차수" },
  { id: "defects", label: "결함" },
];

export function ProjectQualityTab({ projectId }: { projectId: string }) {
  const [sub, setSub] = useState<Sub>("summary");
  const [tick, setTick] = useState(0);
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const members = useAsync(() => listMembers(projectId), [projectId]);
  const [defect, setDefect] = useState<{ id: string | null; preset?: { found_in_result_id: string; title: string } } | null>(null);
  const perms = access.data?.permissions;
  const manage = can(perms, "test.manage");
  const record = can(perms, "test.record");
  const changed = () => setTick((n) => n + 1);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="품질 보기">
        {SUBS.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={sub === s.id}
            className={cx(
              "rounded-full px-3 py-1 text-sm",
              sub === s.id ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700",
            )}
            onClick={() => setSub(s.id)}
          >
            {s.label}
          </button>
        ))}
      </div>
      {sub === "summary" && <Summary projectId={projectId} tick={tick} onOpenDefect={(id) => setDefect({ id })} />}
      {sub === "cases" && <CasesPanel projectId={projectId} members={members.data ?? []} manage={manage} tick={tick} onChanged={changed} />}
      {sub === "runs" && (
        <RunsPanel projectId={projectId} members={members.data ?? []} manage={manage} tick={tick} onChanged={changed} onDefect={(preset) => setDefect({ id: null, preset })} />
      )}
      {sub === "defects" && <DefectsPanel projectId={projectId} record={record} tick={tick} onOpen={(id) => setDefect({ id })} onNew={() => setDefect({ id: null })} />}
      {defect && (
        <DefectDialog
          projectId={projectId}
          id={defect.id}
          preset={defect.preset}
          members={members.data ?? []}
          canCreate={record}
          onClose={() => setDefect(null)}
          onSaved={changed}
        />
      )}
    </div>
  );
}
