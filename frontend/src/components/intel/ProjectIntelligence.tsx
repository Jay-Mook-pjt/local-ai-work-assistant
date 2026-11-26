"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Alert, Badge, Card, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { BASIS_HINT, BASIS_LABEL, BASIS_TONE, percent, remainingLabel } from "@/lib/intelligence";
import { LEVEL_TONE } from "@/lib/risk";
import { DISPLAY_STATUS_LABEL } from "@/lib/task";
import { getProjectIntelligence } from "@/services/intelligence";
import type { Basis, ProjectIntelligence } from "@/types/intelligence";
import type { DisplayStatus } from "@/types/task";

function BasisTag({ basis }: { basis: Basis }) {
  return (
    <Badge className={BASIS_TONE[basis]}>
      <span title={BASIS_HINT[basis]}>{BASIS_LABEL[basis]}</span>
    </Badge>
  );
}

function Title({ children, basis }: { children: ReactNode; basis?: Basis }) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      {children}
      {basis && <BasisTag basis={basis} />}
    </span>
  );
}

function More({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="text-xs text-indigo-600 hover:underline dark:text-indigo-400">
      {children}
    </Link>
  );
}

function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <p className="muted text-xs">{label}</p>
      <p className={cx("mt-1 text-xl font-semibold tabular-nums", tone)}>{value}</p>
      {sub && <p className="muted mt-0.5 text-xs">{sub}</p>}
    </div>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="muted text-sm">{children}</p>;
}

const list = "divide-y divide-slate-200 dark:divide-slate-800";

function Body({ d, id }: { d: ProjectIntelligence; id: string }) {
  const p = d.progress;
  const t = d.tasks;
  const r = d.risk;
  const tasksHref = `/tasks?project=${id}`;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="회의 (지난 · 예정)"
          value={`${p.meetings_held} · ${p.meetings_upcoming}`}
          sub={p.latest_meeting ? `최근 ${p.latest_meeting.date}${p.days_since_latest !== null ? ` (${p.days_since_latest}일 전)` : ""}` : "지난 회의 없음"}
        />
        <Stat
          label="업무 완료율"
          value={percent(p.completion_rate)}
          sub={p.counted_tasks ? `완료 ${p.completed} / ${p.counted_tasks}건 (취소 제외)` : "업무 없음"}
        />
        <Stat label="미완료 · 지연" value={`${t.open} · ${t.overdue}`} sub={`전체 ${t.total}건`} tone={t.overdue ? "text-red-700 dark:text-red-400" : undefined} />
        <Stat
          label="프로젝트 기간"
          value={p.period ? remainingLabel(p.period.remaining_days) : "-"}
          sub={p.period ? `${p.period.start} ~ ${p.period.end} · 경과 ${percent(p.period.elapsed_rate)}` : "시작일·종료일 미입력"}
        />
      </div>
      <p className="muted flex flex-wrap items-center gap-1.5 text-xs">
        <BasisTag basis="RECORD" /> 업무·결정·이슈 화면과 같은 기준으로 센 수치입니다.
        <BasisTag basis="MINUTES" /> AI가 작성한 회의록 내용, <BasisTag basis="AI" /> 로컬 AI 추정입니다. {d.today} 기준.
      </p>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={<Title basis="RECORD">위험 분석</Title>} action={<More href={`/projects/${id}?tab=risks`}>위험 분석 전체</More>}>
          <div className="flex flex-wrap items-center gap-2">
            <Badge className={cx("text-sm", LEVEL_TONE[r.overall.level])}>{r.overall.label}</Badge>
            <p className="min-w-0 basis-full text-sm break-words sm:basis-0 sm:flex-1">{r.overall.reason}</p>
          </div>
          {r.top.length > 0 && (
            <ul className={cx(list, "mt-2")}>
              {r.top.map((s) => (
                <li key={s.id} className="py-2 text-sm">
                  <span className="flex flex-wrap items-center gap-1.5 text-xs">
                    <Badge className={LEVEL_TONE[s.level]}>{s.level_label}</Badge>
                    <span className="muted">{s.type_label}</span>
                  </span>
                  <p className="mt-0.5 font-medium break-words">{s.subject}</p>
                  <p className="muted text-xs break-words">{s.summary}</p>
                </li>
              ))}
            </ul>
          )}
          {r.summary && (
            <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50/50 p-2.5 text-sm dark:border-violet-500/30 dark:bg-violet-500/5">
              <p className="mb-1 flex items-center gap-1.5 text-xs font-semibold">
                AI 요약 <BasisTag basis="AI" />
                {r.summary.stale && <span className="font-normal text-amber-700 dark:text-amber-400">신호가 바뀌어 최신이 아닙니다</span>}
              </p>
              <p className="break-words">{r.summary.text}</p>
            </div>
          )}
        </Card>

        <Card
          title={<Title>다음 회의 확인 사항</Title>}
          action={d.next_checks.next_briefing ? <More href={`/briefings/${d.next_checks.next_briefing.id}`}>다음 회의 브리핑</More> : <More href={`/projects/${id}?tab=briefings`}>브리핑 만들기</More>}
        >
          {p.next_meeting && (
            <p className="mb-2 text-sm">
              다음 회의:{" "}
              <Link href={`/meetings/${p.next_meeting.id}`} className="font-medium hover:text-indigo-600">
                {p.next_meeting.date} {p.next_meeting.title}
              </Link>
            </p>
          )}
          {d.next_checks.items.length === 0 ? (
            <Empty>{d.next_checks.from_meeting ? "최근 회의록에 다음 회의 확인 사항이 없습니다." : "아직 회의록이 없습니다."}</Empty>
          ) : (
            <ul className={list}>
              {d.next_checks.items.map((c, i) => (
                <li key={i} className="py-2 text-sm">
                  <p className="break-words">{c.text}</p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs">
                    <BasisTag basis={c.basis} />
                    <Link href={c.link} className="muted hover:text-indigo-600">
                      {c.source_label}
                      {c.date && ` · ${c.date}`}
                    </Link>
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title={<Title basis="RECORD">업무 현황</Title>} action={<More href={tasksHref}>업무 화면</More>}>
          <dl className="grid grid-cols-3 gap-2 text-center text-sm sm:grid-cols-5">
            {(Object.keys(DISPLAY_STATUS_LABEL) as DisplayStatus[]).map((s) => (
              <div key={s} className="rounded-md bg-slate-50 py-2 dark:bg-slate-800/50">
                <dt className="muted text-xs">{DISPLAY_STATUS_LABEL[s]}</dt>
                <dd className="font-semibold tabular-nums">{t.by_status[s] ?? 0}</dd>
              </div>
            ))}
          </dl>
          <p className="muted mt-2 text-xs">
            담당자 미정 미완료 업무 {t.unassigned_open}건 · 지연은 마감일이 지났거나 &lsquo;지연&rsquo; 상태인 미완료 업무입니다.
          </p>
          {t.overdue_items.length > 0 && (
            <>
              <p className="mt-3 flex items-center justify-between text-xs font-semibold">
                지연 업무 <More href={`${tasksHref}&overdue=1`}>전체 {t.overdue}건</More>
              </p>
              <ul className={list}>
                {t.overdue_items.map((x) => (
                  <li key={x.id} className="py-1.5 text-sm">
                    <p className="break-words">{x.task}</p>
                    <p className="muted text-xs">
                      {x.assignee} · 마감 {x.due_date ?? x.deadline} ·{" "}
                      <Link href={`/meetings/${x.meeting_id}`} className="hover:text-indigo-600">
                        {x.meeting_date} 회의
                      </Link>
                    </p>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Card>

        <Card title={<Title basis="RECORD">반복 이슈</Title>} action={<More href={`/projects/${id}?tab=continuity`}>연속성 분석</More>}>
          {d.repeated_issues.items.length === 0 ? (
            <Empty>두 번 이상 회의에서 나온 이슈가 없습니다.</Empty>
          ) : (
            <ul className={list}>
              {d.repeated_issues.items.map((x, i) => (
                <li key={i} className="py-2 text-sm">
                  <p className="flex flex-wrap items-center gap-1.5">
                    <span className="font-medium break-words">{x.subject}</span>
                    <Badge className="bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300">{x.count}회 회의</Badge>
                    {x.resolved && <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">해결됨</Badge>}
                  </p>
                  <p className="muted mt-0.5 flex flex-wrap gap-x-2 text-xs">
                    {x.meetings.map((m) => (
                      <Link key={m.id} href={`/meetings/${m.id}`} className="hover:text-indigo-600">
                        {m.date}
                      </Link>
                    ))}
                  </p>
                </li>
              ))}
            </ul>
          )}
          {d.repeated_issues.total > d.repeated_issues.items.length && <p className="muted mt-1 text-xs">외 {d.repeated_issues.total - d.repeated_issues.items.length}건</p>}
        </Card>

        <Card title={<Title basis="RECORD">최근 변경된 결정</Title>} action={<More href={`/decisions?view=threads&project=${id}`}>결정 흐름</More>}>
          <p className="muted mb-2 text-xs">
            결정 흐름 {d.decision_changes.threads}개 · 변경 {d.decision_changes.changes}건 · 충돌 {d.decision_changes.conflicts}건
          </p>
          {d.decision_changes.items.length === 0 ? (
            <Empty>바뀌거나 충돌한 결정이 없습니다.</Empty>
          ) : (
            <ul className={list}>
              {d.decision_changes.items.map((e, i) => (
                <li key={i} className="py-2 text-sm">
                  <p className="flex flex-wrap items-center gap-1.5 text-xs">
                    <Badge
                      className={
                        e.kind === "CONFLICT"
                          ? "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300"
                          : "bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300"
                      }
                    >
                      {e.kind === "CONFLICT" ? "충돌" : "변경"}
                    </Badge>
                    <span className="muted">
                      {e.date} · {e.what.join("·")} · 현재 {e.state_label}
                    </span>
                  </p>
                  {e.from && <p className="muted mt-0.5 break-words line-through decoration-slate-400">{e.from}</p>}
                  <p className="break-words">{e.to}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title={<Title basis="RECORD">일정 변경 내역</Title>} action={<More href={`/projects/${id}?tab=continuity`}>연속성 분석</More>}>
          {d.schedule_changes.items.length === 0 ? (
            <Empty>업무 일정이 바뀐 기록이 없습니다.</Empty>
          ) : (
            <>
              {d.schedule_changes.unconfirmed > 0 && (
                <p className="mb-1 text-xs text-amber-700 dark:text-amber-400">상대 표현이라 날짜 확인이 필요한 변경 {d.schedule_changes.unconfirmed}건</p>
              )}
              <ul className={list}>
                {d.schedule_changes.items.map((x, i) => (
                  <li key={i} className="py-2 text-sm">
                    <p className="font-medium break-words">{x.task}</p>
                    <p className="break-words">
                      <span className="muted">{x.before}</span> → {x.after}
                    </p>
                    <p className="muted mt-0.5 text-xs">
                      {x.date} · {x.source_label}
                      {x.kind === "NEEDS_CONFIRMATION" && " · 확인 필요"}
                      {x.by && ` · ${x.by}`}
                    </p>
                  </li>
                ))}
              </ul>
              {d.schedule_changes.total > d.schedule_changes.items.length && <p className="muted mt-1 text-xs">최근 {d.schedule_changes.items.length}건만 표시 (전체 {d.schedule_changes.total}건)</p>}
            </>
          )}
        </Card>

        <Card title={<Title basis="MINUTES">최근 회의</Title>} action={<More href={`/projects/${id}?tab=meetings`}>회의 이력</More>} className="xl:col-span-2">
          {d.recent_meetings.length === 0 ? (
            <Empty>지난 회의가 없습니다.</Empty>
          ) : (
            <ul className={list}>
              {d.recent_meetings.map((m) => (
                <li key={m.id} className="py-2 text-sm">
                  <p className="flex flex-wrap items-center gap-x-2">
                    <Link href={`/meetings/${m.id}`} className="font-medium hover:text-indigo-600">
                      {m.date} {m.title}
                    </Link>
                    <span className="muted text-xs">
                      업무 {m.tasks} · 결정 {m.decisions}
                    </span>
                  </p>
                  <p className="muted mt-0.5 line-clamp-2 text-xs break-words">{m.summary ?? (m.has_minutes ? "요약 없음" : "회의록 없음")}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

/** Project page tab: progress, tasks, repeated issues, changed decisions, schedule changes, risks, recent meetings, next checks. */
export function ProjectIntelligenceTab({ projectId }: { projectId: string }) {
  const { data, error } = useAsync(() => getProjectIntelligence(projectId), [projectId]);
  if (error) return <Alert title="인텔리전스를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return <Body d={data} id={projectId} />;
}
