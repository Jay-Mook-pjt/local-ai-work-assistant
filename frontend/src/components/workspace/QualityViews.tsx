"use client";

// Role-based workspace PHASE 7 — the retest queue and the requirement coverage list of the test & quality screen.
// Decisions (확인 완료 / 다시 열기) go through the existing defect transition route; the hint is a rule, not a decision.

import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Callout, Dialog, EmptyState, FormField, Panel, Spinner, StatusBadge, Tabs, Textarea, notify } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDateTime } from "@/lib/format";
import { rate } from "@/lib/quality";
import { HINT_TONE, STATE_FILTERS, STATE_TONE, matchState } from "@/lib/qualityFlow";
import { moveDefect } from "@/services/quality";
import { getCoverage, getRetestQueue } from "@/services/qualityFlow";
import type { ReqTestState } from "@/types/quality";
import type { RetestItem } from "@/types/qualityFlow";

export function RetestQueue({ projectId, onChanged }: { projectId: string | null; onChanged?: () => void }) {
  const q = useAsync(() => getRetestQueue(projectId), [projectId]);
  const [reopen, setReopen] = useState<RetestItem | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const decide = async (d: RetestItem, to: "VERIFIED" | "REOPENED", why?: string) => {
    setBusy(d.id);
    try {
      await moveDefect(d.id, to, why);
      notify.success(`${d.df_code} → ${to === "VERIFIED" ? "확인 완료" : "재발생"}`);
      setReopen(null);
      setNote("");
      q.reload();
      onChanged?.();
    } catch (e) {
      notify.error("처리하지 못했습니다.", e instanceof Error ? e.message : undefined);
    } finally {
      setBusy(null);
    }
  };
  if (q.error) return <Callout tone="danger">{q.error.message}</Callout>;
  if (!q.data) return <Spinner className="size-4" />;
  if (!q.data.length) return <EmptyState title="재검증할 결함이 없습니다" description="개발자가 '조치 완료'로 바꾼 결함이 여기에 모입니다." />;
  return (
    <>
      <p className="mb-3 text-small text-muted-foreground">
        조치 완료된 결함입니다. 결함을 찾은 테스트 케이스를 조치 후에 다시 수행했는지 함께 보여 줍니다(규칙에 따른 표시이며, 확정은 테스트 관리 권한자가 합니다).
      </p>
      <ul className="space-y-3">
        {q.data.map((d) => (
          <li key={d.id} className="rounded-md border border-border p-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-small">{d.project_code}</span>
              <Link href={`/me/tasks/DEFECT/${d.id}`} className="min-w-0 flex-1 text-body font-medium hover:text-primary">
                {d.df_code} {d.title}
              </Link>
              <Badge tone={d.severity === "CRITICAL" ? "danger" : "neutral"}>{d.severity_label}</Badge>
              <Badge tone={HINT_TONE[d.hint]}>{d.hint_label}</Badge>
            </div>
            <dl className="mt-2 grid gap-x-4 gap-y-1 text-small sm:grid-cols-[6rem_1fr]">
              <dt className="text-muted-foreground">조치 내용</dt>
              <dd className="break-words whitespace-pre-wrap">{d.resolution || "–"}</dd>
              <dt className="text-muted-foreground">조치</dt>
              <dd>
                {d.assignee ?? "담당 없음"} · {d.resolved_at ? formatDateTime(d.resolved_at) : "–"}
                {d.waiting_days != null && ` · ${d.waiting_days}일째 대기`}
              </dd>
              {d.found_in && (
                <>
                  <dt className="text-muted-foreground">발견</dt>
                  <dd>
                    {d.found_in.tc_code} {d.found_in.case_title} · {d.found_in.run_name} {d.found_in.attempt}회차
                  </dd>
                </>
              )}
              {d.retest && (
                <>
                  <dt className="text-muted-foreground">다시 수행</dt>
                  <dd>
                    {d.retest.result_label} · {d.retest.run_name} · {formatDateTime(d.retest.at)}
                  </dd>
                </>
              )}
            </dl>
            <div className="mt-3 flex flex-wrap justify-end gap-2">
              {d.execute_href && d.run_open && (
                <Link href={d.execute_href} className="inline-flex items-center px-2 text-small font-medium text-primary hover:underline">
                  케이스 다시 수행
                </Link>
              )}
              {d.can_decide && (
                <>
                  <Button variant="secondary" size="sm" disabled={busy === d.id} onClick={() => setReopen(d)}>
                    다시 열기
                  </Button>
                  <Button variant="primary" size="sm" loading={busy === d.id} onClick={() => void decide(d, "VERIFIED")}>
                    확인 완료
                  </Button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      <Dialog
        open={reopen !== null}
        onClose={() => setReopen(null)}
        title={reopen ? `${reopen.df_code} 다시 열기` : "다시 열기"}
        description="개발자에게 다시 돌아갑니다. 무엇이 여전히 다른지 적으세요."
        footer={
          <>
            <Button variant="secondary" onClick={() => setReopen(null)}>
              취소
            </Button>
            <Button variant="danger" disabled={!note.trim()} loading={!!reopen && busy === reopen.id} onClick={() => reopen && void decide(reopen, "REOPENED", note.trim())}>
              다시 열기
            </Button>
          </>
        }
      >
        <FormField id="reopen-note" label="사유" required>
          <Textarea id="reopen-note" rows={3} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} />
        </FormField>
      </Dialog>
    </>
  );
}

export function CoverageList({ projectId }: { projectId: string }) {
  const cov = useAsync(() => getCoverage(projectId), [projectId]);
  const [filter, setFilter] = useState<ReqTestState | "ALL" | "GAP">("GAP");
  const c = cov.data;
  if (cov.error) return <Callout tone="danger">{cov.error.message}</Callout>;
  if (!c) return <Spinner className="size-4" />;
  const rows = c.rows.filter((r) => matchState(r.state, filter));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-small">
        <span>
          대상 요구사항 <b className="tabular-nums">{c.counted}</b>
        </span>
        <span>
          커버리지 <b className="tabular-nums">{rate(c.coverage)}</b>
        </span>
        <span>
          통과 <b className="tabular-nums">{rate(c.pass_rate)}</b>
        </span>
      </div>
      <Tabs
        variant="segmented"
        label="테스트 상태"
        value={filter}
        onChange={setFilter}
        className="flex-wrap"
        tabs={STATE_FILTERS.map((f) => ({ id: f.id, label: f.label, count: f.id === "ALL" ? c.counted : f.id === "GAP" ? c.counted - c.by_state.PASS : c.by_state[f.id] }))}
      />
      {rows.length === 0 ? (
        <p className="text-small text-muted-foreground">해당하는 요구사항이 없습니다.</p>
      ) : (
        <Panel bodyClassName="divide-y divide-border p-0">
          {rows.map((r) => (
            <div key={r.id} className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-start sm:gap-3">
              <div className="flex min-w-0 flex-1 items-center gap-2">
                <span className="shrink-0 font-mono text-small">{r.req_code}</span>
                <Link href={`/projects/${projectId}?tab=requirements`} className="min-w-0 truncate text-body hover:text-primary">
                  {r.title}
                </Link>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {r.cases.map((x) => (
                  <span key={x.id} className="text-caption text-muted-foreground" title={x.title}>
                    {x.tc_code} {x.latest_result_label}
                  </span>
                ))}
                <StatusBadge status={r.state} label={r.state_label} tone={STATE_TONE[r.state]} />
              </div>
            </div>
          ))}
        </Panel>
      )}
      <p className="text-caption text-muted-foreground">{c.note}</p>
    </div>
  );
}
