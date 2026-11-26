"use client";

import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { type Placed, REQ_STATUS_LABEL, REQ_STATUS_TONE, drawable, layoutGraph, pctText } from "@/lib/req";
import { can } from "@/lib/si";
import { decideLink, traceGraph, traceIntegrity, traceMatrix, traceObjects, traceProposals } from "@/services/req";
import { getAccess } from "@/services/si";
import type { ObjType, ReqStatus } from "@/types/req";
import type { CellItem } from "@/types/trace";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const TYPE_TONE: Partial<Record<ObjType, string>> = {
  REQUIREMENT: "fill-indigo-100 stroke-indigo-400 dark:fill-indigo-500/20",
  WBS: "fill-sky-100 stroke-sky-400 dark:fill-sky-500/20",
  TASK: "fill-cyan-100 stroke-cyan-400 dark:fill-cyan-500/20",
  MEETING: "fill-amber-100 stroke-amber-400 dark:fill-amber-500/20",
  DECISION: "fill-amber-50 stroke-amber-300 dark:fill-amber-500/10",
  ISSUE: "fill-rose-100 stroke-rose-400 dark:fill-rose-500/20",
  DELIVERABLE: "fill-emerald-100 stroke-emerald-400 dark:fill-emerald-500/20",
  CHANGE_REQUEST: "fill-orange-100 stroke-orange-400 dark:fill-orange-500/20",
};
const PICK_TYPES: { type: ObjType; label: string }[] = [
  { type: "REQUIREMENT", label: "요구사항" },
  { type: "WBS", label: "WBS" },
  { type: "DELIVERABLE", label: "산출물" },
  { type: "CHANGE_REQUEST", label: "변경 요청" },
  { type: "MEETING", label: "회의" },
  { type: "TASK", label: "회의 업무" },
];

function Rate({ label, value, sub, warn }: { label: string; value: string; sub: string; warn?: boolean }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
      <p className="muted text-[11px]">{label}</p>
      <p className={cx("text-lg font-semibold tabular-nums", warn && "text-amber-700 dark:text-amber-400")}>{value}</p>
      <p className="muted text-[11px]">{sub}</p>
    </div>
  );
}

function Chips({ items, onPick }: { items: CellItem[]; onPick: (t: ObjType, id: string) => void }) {
  if (!items.length) return <span className="muted text-xs">-</span>;
  return (
    <div className="flex flex-col gap-0.5">
      {items.map((c) => (
        <button key={`${c.type}${c.id}${c.relation}`} type="button" className="max-w-52 truncate text-left text-xs hover:text-indigo-600 dark:hover:text-indigo-400" title={`${c.type_label} · ${c.relation_label} · ${c.label}`} onClick={() => onPick(c.type, c.id)}>
          <span className="muted">{c.type_label}</span> {c.label}
        </button>
      ))}
    </div>
  );
}

// ---- graph ---------------------------------------------------------------------------------------------------

const COL = 240;
const ROW = 54;
const NODE_W = 190;
const NODE_H = 32;

function Graph({ projectId, root, onRoot }: { projectId: string; root: { type: ObjType; id: string }; onRoot: (t: ObjType, id: string) => void }) {
  const [depth, setDepth] = useState(2);
  const [proposed, setProposed] = useState(false);
  const g = useAsync(() => traceGraph(projectId, root.type, root.id, depth, proposed), [projectId, root.type, root.id, depth, proposed]);
  if (g.error) return <Alert>{g.error.message}</Alert>;
  if (!g.data) return <Loading />;
  const rootKey = g.data.root;
  const { placed, width, height } = layoutGraph(g.data.nodes, COL, ROW);
  const at = new Map(placed.map((p) => [p.key, p]));
  const edges = drawable(g.data.edges, placed);
  const pad = 12;
  const anchor = (p: Placed, right: boolean) => ({ x: pad + p.x + (right ? NODE_W : 0), y: pad + p.y + NODE_H / 2 });
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-1">
          단계
          <select className="field w-16 py-1 text-xs" value={depth} onChange={(e) => setDepth(+e.target.value)} aria-label="그래프 단계">
            {[1, 2, 3].map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={proposed} onChange={(e) => setProposed(e.target.checked)} /> 제안된 연결도 보기
        </label>
        <span className="muted">
          객체 {g.data.nodes.length}개 · 연결 {edges.length}개{g.data.truncated && " · 너무 많아 일부만 표시"} · 노드를 누르면 그 객체를 중심으로 다시 그립니다
          {edges.length > 10 && " · 연결이 많아 관계 이름은 선에 마우스를 올리면 보입니다"}
        </span>
      </div>
      <div className="overflow-auto rounded-lg border border-slate-200 dark:border-slate-700" style={{ maxHeight: 520 }}>
        <svg width={width + pad * 2} height={height + pad * 2} role="img" aria-label="추적성 그래프" className="block text-slate-700 dark:text-slate-200">
          <defs>
            <marker id="trace-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" className="fill-slate-500" />
            </marker>
          </defs>
          {edges.map((e, i) => {
            const s = at.get(e.source)!;
            const t = at.get(e.target)!;
            const forward = s.x <= t.x;
            const a = anchor(s, forward);
            const b = anchor(t, !forward);
            const same = s.x === t.x;
            const path = same ? `M${a.x},${a.y} C${a.x + 40},${a.y} ${b.x + 40},${b.y} ${b.x},${b.y}` : `M${a.x},${a.y} C${(a.x + b.x) / 2},${a.y} ${(a.x + b.x) / 2},${b.y} ${b.x},${b.y}`;
            return (
              <g key={i}>
                <title>{`${at.get(e.source)?.label} → ${e.relation_label} → ${at.get(e.target)?.label}`}</title>
                <path d={path} className={cx("fill-none", e.approval_status === "PROPOSED" ? "stroke-amber-500" : e.origin === "SYSTEM" ? "stroke-slate-300 dark:stroke-slate-600" : "stroke-slate-500")} strokeWidth={1.3} strokeDasharray={e.approval_status === "PROPOSED" ? "4 3" : undefined} markerEnd="url(#trace-arrow)" />
                {edges.length <= 10 && (
                  <text x={(a.x + b.x) / 2 + (same ? 30 : 0)} y={(a.y + b.y) / 2 - 3} textAnchor="middle" className="fill-slate-500 text-[9px]">
                    {e.relation_label}
                  </text>
                )}
              </g>
            );
          })}
          {placed.map((p) => (
            <g key={p.key} className="cursor-pointer" onClick={() => onRoot(p.type, p.id)}>
              <title>{`${p.type_label} · ${p.label}`}</title>
              <rect x={pad + p.x} y={pad + p.y} width={NODE_W} height={NODE_H} rx={6} className={cx(TYPE_TONE[p.type] ?? "fill-slate-100 stroke-slate-400", p.key === rootKey && "stroke-2")} strokeWidth={p.key === rootKey ? 2 : 1} />
              <text x={pad + p.x + 8} y={pad + p.y + 13} className="fill-slate-500 text-[9px]">
                {p.type_label}
              </text>
              <text x={pad + p.x + 8} y={pad + p.y + 26} className="fill-current text-[11px]">
                {p.label.length > 24 ? `${p.label.slice(0, 23)}…` : p.label}
              </text>
            </g>
          ))}
        </svg>
      </div>
      <p className="muted text-xs">진한 선 = 확정 연결, 연한 선 = 기존 기록에서 나온 연결(회의·업무·WBS 선후행), 주황 점선 = 제안(확정 전).</p>
    </div>
  );
}

function RootPicker({ projectId, value, onChange }: { projectId: string; value: { type: ObjType; id: string } | null; onChange: (t: ObjType, id: string) => void }) {
  const [type, setType] = useState<ObjType>(value?.type ?? "REQUIREMENT");
  const objs = useAsync(() => traceObjects(projectId, type), [projectId, type]);
  return (
    <div className="flex flex-wrap gap-2">
      <select className="field w-32 py-1.5 text-sm" aria-label="중심 유형" value={type} onChange={(e) => setType(e.target.value as ObjType)}>
        {PICK_TYPES.map((t) => (
          <option key={t.type} value={t.type}>
            {t.label}
          </option>
        ))}
      </select>
      <select className="field min-w-56 flex-1 py-1.5 text-sm" aria-label="중심 객체" value={value?.type === type ? value.id : ""} onChange={(e) => e.target.value && onChange(type, e.target.value)}>
        <option value="">중심 객체 선택</option>
        {objs.data?.map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

// ---- tab -------------------------------------------------------------------------------------------------------

export function ProjectTraceTab({ projectId }: { projectId: string }) {
  const [tick, setTick] = useState(0);
  const matrix = useAsync(() => traceMatrix(projectId), [projectId, tick]);
  const props = useAsync(() => traceProposals(projectId), [projectId, tick]);
  const integ = useAsync(() => traceIntegrity(projectId), [projectId, tick]);
  const access = useAsync(() => getAccess(projectId), [projectId]);
  const [root, setRoot] = useState<{ type: ObjType; id: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const decide = can(access.data?.permissions, "link.decide");
  const pick = (type: ObjType, id: string) => {
    setRoot({ type, id });
    document.getElementById("trace-graph")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setTick((n) => n + 1);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const m = matrix.data;
  return (
    <div className="space-y-4">
      {matrix.error && <Alert>{matrix.error.message}</Alert>}
      {!m && !matrix.error && <Loading />}
      {m && (
        <Card title="추적 커버리지" action={<span className="muted text-xs">{m.note}</span>}>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
            <Rate label="구현 연결 (승인 이후 요구사항)" value={pctText(m.summary.development_rate)} sub={`${m.summary.with_development}/${m.summary.counted}건 — WBS·업무·산출물`} warn={(m.summary.development_rate ?? 1) < 1} />
            <Rate label="설계 산출물 연결" value={pctText(m.summary.design_rate)} sub={`${m.summary.with_design}/${m.summary.counted}건`} />
            <Rate label="근거 회의·결정 연결" value={pctText(m.summary.source_rate)} sub={`${m.summary.with_source}건 (기각·보류 제외)`} />
            {m.test_available && (
              <Rate
                label="검증 테스트 연결"
                value={pctText(m.summary.test_rate ?? null)}
                sub={`${m.summary.with_test ?? 0}/${m.summary.counted}건 · 최근 통과 ${m.summary.test_passed ?? 0}건`}
              />
            )}
            <Rate label="확정 대기 제안" value={String(props.data?.length ?? "-")} sub="AI·규칙이 만든 연결" warn={!!props.data?.length} />
          </div>
          {(m.gaps.no_development.length > 0 || m.gaps.orphan_wbs.length > 0 || m.gaps.orphan_design.length > 0) && (
            <div className="mt-3 grid gap-3 text-sm md:grid-cols-3">
              {[
                ["구현 연결이 없는 승인 요구사항", m.gaps.no_development, "REQUIREMENT"],
                ["요구사항과 연결되지 않은 WBS 작업", m.gaps.orphan_wbs, "WBS"],
                ["요구사항과 연결되지 않은 설계 산출물", m.gaps.orphan_design, "DELIVERABLE"],
              ].map(([title, items, type]) => (
                <div key={title as string}>
                  <p className="mb-1 text-xs font-semibold">
                    {title as string} <span className="muted">{(items as unknown[]).length}건</span>
                  </p>
                  <ul className="max-h-36 space-y-0.5 overflow-y-auto text-xs">
                    {(items as { id: string; label: string }[]).map((x) => (
                      <li key={x.id}>
                        <button type="button" className="text-left hover:text-indigo-600" onClick={() => pick(type as ObjType, x.id)}>
                          {x.label}
                        </button>
                      </li>
                    ))}
                    {!(items as unknown[]).length && <li className="muted">없음</li>}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {m && (
        <Card title="요구사항 추적 매트릭스">
          {m.rows.length === 0 ? (
            <EmptyState icon="check" title="요구사항이 없습니다" description="‘요구사항’ 탭에서 등록하고, 상세 창의 ‘추적성 연결’로 WBS·산출물·회의를 연결하세요." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[64rem] text-sm">
                <thead>
                  <tr className="muted border-b border-slate-200 text-left text-xs whitespace-nowrap dark:border-slate-700">
                    <th className="sticky left-0 min-w-56 bg-white py-1.5 pr-2 font-medium dark:bg-slate-900">요구사항</th>
                    {m.columns.map((c) => (
                      <th key={c.key} className="py-1.5 pr-2 font-medium">
                        {c.label}
                        {c.key === "test" && <span className="muted font-normal"> (테스트 케이스·테스트 산출물)</span>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {m.rows.map((r) => (
                    <tr key={r.id} className={cx("border-b border-slate-100 align-top dark:border-slate-800", !r.counted && "opacity-70")}>
                      <td className="sticky left-0 bg-white py-1.5 pr-2 dark:bg-slate-900">
                        <button type="button" className="text-left hover:text-indigo-600 dark:hover:text-indigo-400" onClick={() => pick("REQUIREMENT", r.id)}>
                          <span className="font-mono text-xs whitespace-nowrap">{r.req_code}</span> {r.title}
                        </button>
                        <div>
                          <Badge className={REQ_STATUS_TONE[r.status as ReqStatus]}>{REQ_STATUS_LABEL[r.status as ReqStatus]}</Badge>
                          {r.counted && !r.cells.development.length && <span className="ml-1 text-[11px] text-amber-700 dark:text-amber-400">구현 연결 없음</span>}
                        </div>
                      </td>
                      {m.columns.map((c) => (
                        <td key={c.key} className="py-1.5 pr-2">
                          <Chips items={r.cells[c.key]} onPick={pick} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      <div id="trace-graph">
        <Card title="연결 그래프">
          <div className="space-y-3">
            <RootPicker projectId={projectId} value={root} onChange={(t, id) => setRoot({ type: t, id })} />
            {root ? <Graph projectId={projectId} root={root} onRoot={(t, id) => setRoot({ type: t, id })} /> : <p className="muted text-sm">중심 객체를 고르거나, 매트릭스에서 요구사항·연결 항목을 누르세요.</p>}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="확정 대기 제안">
          {error && <Alert>{error}</Alert>}
          {props.data && props.data.length === 0 && <p className="muted text-sm">확정을 기다리는 제안이 없습니다.</p>}
          <ul className="space-y-2 text-sm">
            {props.data?.map((p) => (
              <li key={p.id} className="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
                <p>
                  <span className="muted text-xs">{p.source?.type_label}</span> {p.source?.label ?? "(없는 대상)"} <b className="text-xs">→ {p.relation_label} →</b>{" "}
                  <span className="muted text-xs">{p.target?.type_label}</span> {p.target?.label ?? "(없는 대상)"}
                </p>
                <p className="muted text-xs">
                  {p.origin === "AI" ? "AI 제안" : "규칙 제안"}
                  {p.confidence !== null && ` · 신뢰도 ${Math.round(p.confidence * 100)}%`} · {p.created_by}
                  {!p.valid && " · 대상이 바뀌어 확정할 수 없음"}
                </p>
                {decide && (
                  <div className="mt-1 flex gap-1.5">
                    <Button className="px-2 py-0.5 text-xs" disabled={busy || !p.valid} onClick={() => void act(() => decideLink(p.id, true))}>
                      확정
                    </Button>
                    <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={busy} onClick={() => void act(() => decideLink(p.id, false))}>
                      거절
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
          {!decide && props.data && props.data.length > 0 && <p className="muted mt-2 text-xs">PM·PL이 확정하거나 거절합니다.</p>}
        </Card>
        <Card title="연결 점검">
          {integ.data && (
            <>
              <p className="muted mb-2 text-xs">저장된 연결 {integ.data.checked}개를 점검했습니다. 문제가 있는 연결은 화면에서 숨기며, 지우지 않고 보고만 합니다.</p>
              {integ.data.problems.length === 0 ? (
                <p className="text-sm text-emerald-700 dark:text-emerald-400">문제 없음</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {integ.data.problems.map((p) => (
                    <li key={`${p.link_id}${p.side}`}>
                      <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">{p.label}</Badge> {p.other_label ?? "?"} — {p.relation_label} — {p.type_label}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </Card>
      </div>
    </div>
  );
}
