"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Badge, Card, cx } from "@/components/common/ui";
import { TimeLink } from "@/components/meeting/MinutesView";
import { SourceChip } from "@/components/meeting/SourceChip";
import type { ContinuityAnalysis, ContinuityDecision, ContinuityTask, HistoricalContext, MeetingMinutes } from "@/types/meeting";

const STATUS: Record<string, string> = {
  PENDING: "대기",
  IN_PROGRESS: "진행 중",
  DONE: "완료",
  COMPLETED: "완료",
  DELAYED: "지연",
  ON_HOLD: "보류",
  CANCELLED: "취소",
  UNKNOWN: "확인 필요",
  UNCONFIRMED: "확인 필요",
  OPEN: "미해결",
  RESOLVED: "해결",
  UNRESOLVED: "미해결",
  ACTIVE: "유효",
  CHANGED: "변경됨",
};
const CHANGE: Record<ContinuityDecision["change"], string> = { REAFFIRMED: "유지", CHANGED: "변경", CANCELLED: "취소", ON_HOLD: "보류" };
const DONE = new Set(["DONE", "COMPLETED"]);

/**
 * AI said X; is X confirmed in the project now? Keeps AI analysis and user-confirmed data apart (rule 9).
 */
function Approval({ said, current, unconfirmed }: { said: string; current?: string | null; unconfirmed?: boolean }) {
  if (unconfirmed) return <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">확인 필요</Badge>;
  if (current == null) return null;
  const applied = current === said || (DONE.has(said) && DONE.has(current));
  return applied ? (
    <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">반영됨</Badge>
  ) : (
    <span title="프로젝트 메모리 탭에서 승인하면 반영됩니다">
      <Badge className="bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">승인 전 · 현재 {STATUS[current] ?? current}</Badge>
    </span>
  );
}

function Group({ title, count, tone, children }: { title: string; count: number; tone?: string; children: ReactNode }) {
  if (!count) return null;
  return (
    <div>
      <p className={cx("mb-1.5 text-xs font-semibold", tone)}>
        {title} ({count})
      </p>
      <ul className="space-y-2">{children}</ul>
    </div>
  );
}

function Quote({ text, ts, onJump }: { text?: string; ts?: string; onJump?: (ts: string) => void }) {
  if (!text) return null;
  return (
    <p className="muted mt-1 text-xs">
      이번 회의: &ldquo;{text}&rdquo; {ts && <TimeLink ts={ts} onJump={onJump} />}
    </p>
  );
}

function TaskRow({ t, onJump, unconfirmed }: { t: ContinuityTask; onJump?: (ts: string) => void; unconfirmed?: boolean }) {
  return (
    <li className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{t.text}</span>
        {!unconfirmed && t.status && (
          <span className="text-xs">
            <span className="muted">{STATUS[t.previous_status ?? ""] ?? t.previous_status ?? "?"}</span> → <b>{STATUS[t.status] ?? t.status}</b>
          </span>
        )}
        <Approval said={t.status ?? ""} current={t.current_status} unconfirmed={unconfirmed} />
      </div>
      <p className="muted mt-0.5 text-xs">
        담당 {t.assignee ?? "미확인"} · 기한 {t.deadline ?? "미확인"} · <SourceChip s={t} />
      </p>
      <Quote text={t.evidence} ts={t.timestamp} onJump={onJump} />
      {t.note && <p className="muted text-xs">({t.note})</p>}
    </li>
  );
}

/**
 * "이전 회의와의 연속성" — PHASE 8-7 result view. Everything here is the verified AI analysis;
 * changes to earlier records only take effect after approval in the 프로젝트 메모리 tab.
 */
export function ContinuityView({
  meetingId,
  minutes,
  onJump,
}: {
  meetingId: string;
  minutes: MeetingMinutes & { continuity_analysis?: ContinuityAnalysis | null; historical_context?: HistoricalContext | null };
  onJump?: (ts: string) => void;
}) {
  const c = minutes.continuity_analysis;
  const h = minutes.historical_context;
  if (!c) return null;
  const linked = new Set((c.discussion_links ?? []).map((l) => l.index));
  const fresh = minutes.discussion_items.filter((_, i) => !linked.has(i));
  const progressCount = c.completed_items.length + c.ongoing_items.length + c.delayed_items.length + c.stopped_items.length;
  const chips: [string, number, string][] = [
    ["완료", c.completed_items.length, "text-emerald-700 dark:text-emerald-400"],
    ["진행", c.ongoing_items.length + c.carried_over_items.length, "text-indigo-700 dark:text-indigo-300"],
    ["지연", c.delayed_items.length, "text-red-700 dark:text-red-400"],
    ["확인 필요", c.unconfirmed_items.length, "text-amber-700 dark:text-amber-400"],
    ["신규 업무", c.new_items.length, ""],
    ["변경된 결정", c.changed_decisions.length, "text-red-700 dark:text-red-400"],
  ];
  return (
    <Card
      title="이전 회의와의 연속성"
      action={
        <Link href={`/meetings/${meetingId}?tab=project`} className="text-xs text-indigo-600 hover:underline dark:text-indigo-400">
          변경 승인하기 →
        </Link>
      }
    >
      <div className="space-y-6 text-sm">
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
          {chips.map(([label, n, tone]) => (
            <span key={label} className={n ? tone : "muted"}>
              {label} <b>{n}</b>
            </span>
          ))}
        </div>
        <p className="muted -mt-3 text-xs">AI가 이번 회의 전사문에서 근거를 확인한 분석입니다. 이전 회의의 업무·결정·이슈는 승인하기 전까지 바뀌지 않습니다.</p>

        {h && h.related_meetings.length > 0 && (
          <section>
            <h3 className="mb-1.5 text-sm font-semibold">이전 회의와 연결된 사항</h3>
            <ul className="space-y-1">
              {h.related_meetings.map((m) => (
                <li key={m.meeting_id} className="flex flex-wrap items-center gap-2">
                  <SourceChip s={m} />
                  <span className="muted text-xs">{m.relevance_reason}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section>
          <h3 className="mb-1.5 text-sm font-semibold">이번 회의의 새로운 논의사항</h3>
          {fresh.length ? (
            <ul className="list-disc space-y-0.5 pl-5">
              {fresh.map((d, i) => (
                <li key={i}>{d.topic || d.content}</li>
              ))}
            </ul>
          ) : (
            <p className="muted text-xs">모든 논의가 이전 회의와 이어집니다.</p>
          )}
        </section>

        {(c.changed_decisions.length > 0 || c.reaffirmed_decisions.length > 0) && (
          <section className="space-y-3">
            <h3 className="text-sm font-semibold">이전 결정사항의 진행상황</h3>
            {[...c.changed_decisions, ...c.reaffirmed_decisions].map((d, i) => (
              <div key={i} className={cx("rounded-lg border p-2.5", d.change === "REAFFIRMED" ? "border-slate-200 dark:border-slate-800" : "border-red-200 dark:border-red-500/30")}>
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <Badge className={d.change === "REAFFIRMED" ? "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300" : "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300"}>
                    {CHANGE[d.change]}
                  </Badge>
                  <SourceChip s={d} />
                  {d.change !== "REAFFIRMED" && d.current_status != null && <Approval said={d.change === "CHANGED" ? "CHANGED" : d.change} current={d.current_status} />}
                </div>
                {d.change === "REAFFIRMED" ? (
                  <p>{d.before}</p>
                ) : (
                  <>
                    <p>
                      <span className="muted text-xs">변경 전 </span>
                      <span className="line-through opacity-70">{d.before}</span>
                    </p>
                    <p>
                      <span className="muted text-xs">변경 후 </span>
                      <b>{d.change === "CHANGED" ? d.after : CHANGE[d.change]}</b>
                    </p>
                  </>
                )}
                <Quote text={d.evidence} ts={d.timestamp} onJump={onJump} />
              </div>
            ))}
          </section>
        )}

        <section className="space-y-3">
          <h3 className="text-sm font-semibold">이전 업무 진행상황</h3>
          {progressCount + c.unconfirmed_items.length === 0 && <p className="muted text-xs">이전 회의의 미완료 업무가 없습니다.</p>}
          <Group title="완료된 업무" count={c.completed_items.length} tone="text-emerald-700 dark:text-emerald-400">
            {c.completed_items.map((t, i) => (
              <TaskRow key={i} t={t} onJump={onJump} />
            ))}
          </Group>
          <Group title="진행 중" count={c.ongoing_items.length}>
            {c.ongoing_items.map((t, i) => (
              <TaskRow key={i} t={t} onJump={onJump} />
            ))}
          </Group>
          <Group title="지연" count={c.delayed_items.length} tone="text-red-700 dark:text-red-400">
            {c.delayed_items.map((t, i) => (
              <TaskRow key={i} t={t} onJump={onJump} />
            ))}
          </Group>
          <Group title="보류·취소" count={c.stopped_items.length}>
            {c.stopped_items.map((t, i) => (
              <TaskRow key={i} t={t} onJump={onJump} />
            ))}
          </Group>
          <Group title="미완료 · 이번 회의에서 확인되지 않음" count={c.unconfirmed_items.length} tone="text-amber-700 dark:text-amber-400">
            {c.unconfirmed_items.map((t, i) => (
              <TaskRow key={i} t={t} unconfirmed />
            ))}
          </Group>
        </section>

        <section className="space-y-3">
          <h3 className="text-sm font-semibold">이번 회의 업무</h3>
          <Group title="이전 업무를 이어서 하는 업무" count={c.carried_over_items.length}>
            {c.carried_over_items.map((t, i) => (
              <li key={i} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
                <p className="font-medium">{t.task}</p>
                <p className="muted mt-0.5 text-xs">
                  {t.assignee} · {t.deadline} · 이전 업무 &lsquo;{t.text}&rsquo; <SourceChip s={t} />
                </p>
              </li>
            ))}
          </Group>
          <Group title="신규 업무" count={c.new_items.length}>
            {c.new_items.map((t, i) => (
              <li key={i} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
                <p className="font-medium">{t.task}</p>
                <p className="muted mt-0.5 text-xs">
                  {t.assignee} · {t.deadline}
                </p>
              </li>
            ))}
          </Group>
          {!c.carried_over_items.length && !c.new_items.length && <p className="muted text-xs">이번 회의에서 배정된 업무가 없습니다.</p>}
        </section>

        {(c.resolved_issues.length > 0 || c.unresolved_issues.length > 0) && (
          <section className="space-y-3">
            <h3 className="text-sm font-semibold">이전 이슈</h3>
            <Group title="해결된 이슈" count={c.resolved_issues.length} tone="text-emerald-700 dark:text-emerald-400">
              {c.resolved_issues.map((x, i) => (
                <li key={i} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="flex flex-wrap items-center gap-2">
                    <span>{x.text}</span>
                    <SourceChip s={x} />
                    {x.current_status != null && <Approval said="RESOLVED" current={x.current_status} />}
                  </div>
                  <Quote text={x.evidence} ts={x.timestamp} onJump={onJump} />
                </li>
              ))}
            </Group>
            <Group title="해결되지 않았거나 확인되지 않은 이슈" count={c.unresolved_issues.length}>
              {c.unresolved_issues.map((x, i) => (
                <li key={i} className="rounded-lg border border-slate-200 p-2.5 dark:border-slate-800">
                  <div className="flex flex-wrap items-center gap-2">
                    <span>{x.text}</span>
                    <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">{STATUS[x.status] ?? x.status}</Badge>
                    <SourceChip s={x} />
                  </div>
                  <Quote text={x.evidence} ts={x.timestamp} onJump={onJump} />
                </li>
              ))}
            </Group>
          </section>
        )}

        {c.next_meeting_agenda.length > 0 && (
          <section>
            <h3 className="mb-1.5 text-sm font-semibold">
              다음 회의 추천 안건 <Badge className="ml-1 bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">AI 추천</Badge>
            </h3>
            <ul className="list-disc space-y-0.5 pl-5">
              {c.next_meeting_agenda.map((x, i) => (
                <li key={i}>{x}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Card>
  );
}
