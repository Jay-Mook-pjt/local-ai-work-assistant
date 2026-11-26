"use client";

import Link from "next/link";
import { useState } from "react";
import { Icon, type IconName } from "@/components/common/Icon";
import { Alert, Badge, Card, EmptyState, Loading, PageHeader, cx } from "@/components/common/ui";
import { ProjectStatusBadge } from "@/components/project/ProjectDialogs";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { LEVEL_TONE } from "@/lib/risk";
import { pct, scheduleGap } from "@/lib/si";
import { commonIssues } from "@/services/ai";
import { getPortfolio } from "@/services/si";
import type { PortfolioRow } from "@/types/si";

function Tile({ icon, label, value, sub, tone }: { icon: IconName; label: string; value: string | number; sub?: string; tone: string }) {
  return (
    <div className="card flex items-center gap-3 p-4">
      <div className={cx("rounded-lg p-2.5", tone)}>
        <Icon name={icon} className="h-5 w-5" />
      </div>
      <div className="min-w-0">
        <p className="muted text-xs">{label}</p>
        <p className="text-2xl font-bold tabular-nums">{value}</p>
        {sub && <p className="muted line-clamp-2 text-[11px] leading-snug">{sub}</p>}
      </div>
    </div>
  );
}

/** Completion (bar) against elapsed time (marker). */
function Progress({ r }: { r: PortfolioRow }) {
  const done = r.completion_rate;
  const elapsed = r.period?.elapsed_rate ?? null;
  const gap = scheduleGap(r);
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-xs">
        <span className="muted">
          업무 완료율 <b className="text-slate-900 tabular-nums dark:text-slate-100">{pct(done)}</b>
          {r.counted_tasks > 0 && <span className="muted"> ({r.completed_tasks}/{r.counted_tasks})</span>}
        </span>
        <span className="muted">기간 경과 {pct(elapsed)}</span>
      </div>
      <div className="relative h-2 rounded-full bg-slate-200 dark:bg-slate-700" aria-label={`업무 완료율 ${pct(done)}, 기간 경과 ${pct(elapsed)}`}>
        <div className={cx("h-2 rounded-full", r.behind_schedule ? "bg-red-500" : "bg-indigo-500")} style={{ width: `${Math.round((done ?? 0) * 100)}%` }} />
        {elapsed !== null && <div className="absolute -top-1 h-4 w-0.5 bg-slate-700 dark:bg-slate-200" style={{ left: `${Math.round(elapsed * 100)}%` }} title="기간 경과" />}
      </div>
      {gap && <p className={cx("mt-1 text-xs", r.behind_schedule ? "font-medium text-red-700 dark:text-red-400" : "muted")}>{gap}</p>}
    </div>
  );
}

function ProjectCard({ r }: { r: PortfolioRow }) {
  const closed = r.status === "COMPLETED" || r.status === "ARCHIVED";
  return (
    <div className={cx("card flex flex-col gap-3 p-4", closed && "opacity-75")}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Link href={`/projects/${r.id}?tab=intelligence`} className="font-semibold hover:text-indigo-600 dark:hover:text-indigo-400">
            {r.name}
          </Link>
          <p className="muted text-xs">
            <span className="font-mono">{r.project_code}</span>
            {r.customer_name && <> · {r.customer_name}</>}
          </p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <ProjectStatusBadge status={r.status} />
          <Badge className={LEVEL_TONE[r.risk.overall.level]}>위험 {r.risk.overall.label}</Badge>
        </div>
      </div>
      <dl className="grid grid-cols-[4.5rem_1fr] gap-x-2 gap-y-1 text-xs">
        <dt className="muted">PM · PL</dt>
        <dd className="truncate">
          {r.pm.length || r.pl.length ? (
            <>
              {r.pm.join(", ") || "-"} · {r.pl.join(", ") || "-"} <span className="muted">(구성원 {r.member_count}명)</span>
            </>
          ) : (
            <span className="muted">지정 안 됨{r.manager_text && ` · 담당자 메모: ${r.manager_text}`}</span>
          )}
        </dd>
        <dt className="muted">단계</dt>
        <dd>{r.phase.total ? `${r.phase.current ?? "진행 중인 단계 없음"} (${r.phase.done}/${r.phase.total} 완료)` : <span className="muted">단계 미설정</span>}</dd>
        <dt className="muted">기간</dt>
        <dd>
          {r.start_date ? formatDate(r.start_date) : "-"} ~ {r.end_date ? formatDate(r.end_date) : "-"}
          {r.period && r.period.remaining_days >= 0 && !closed && <span className="muted"> · {r.period.remaining_days}일 남음</span>}
        </dd>
      </dl>
      <Progress r={r} />
      {r.wbs && (
        <p className="text-xs">
          <Link href={`/projects/${r.id}?tab=wbs`} className="hover:text-indigo-600">
            WBS 진행률 <b className="tabular-nums">{r.wbs.progress === null ? "-" : `${r.wbs.progress}%`}</b> ({r.wbs.done}/{r.wbs.tasks})
          </Link>
          {r.wbs.overdue + r.wbs.behind > 0 && <span className="text-red-700 dark:text-red-400"> · 지연 {r.wbs.overdue + r.wbs.behind}</span>}
          {r.wbs.project_slip_days > 0 && <span className="text-red-700 dark:text-red-400"> · 종료 {r.wbs.project_slip_days}일 늦어질 예상</span>}
          {!r.wbs.baseline_set && <span className="muted"> · 기준 일정 미확정</span>}
        </p>
      )}
      {r.trace.counted > 0 && (
        <p className="text-xs">
          <Link href={`/projects/${r.id}?tab=trace`} className="hover:text-indigo-600">
            요구사항 구현 연결 <b className="tabular-nums">{Math.round((r.trace.development_rate ?? 0) * 100)}%</b> ({r.trace.counted - r.trace.no_development}/{r.trace.counted})
          </Link>
          {r.trace.proposed_links > 0 && <span className="text-amber-700 dark:text-amber-400"> · 확정 대기 연결 {r.trace.proposed_links}</span>}
        </p>
      )}
      {(r.quality.cases > 0 || r.quality.open_defects > 0) && (
        <p className="text-xs">
          <Link href={`/projects/${r.id}?tab=quality`} className="hover:text-indigo-600">
            테스트 커버리지 <b className="tabular-nums">{r.quality.coverage === null ? "-" : `${Math.round(r.quality.coverage * 100)}%`}</b> · 통과{" "}
            <b className="tabular-nums">{r.quality.pass_rate === null ? "-" : `${Math.round(r.quality.pass_rate * 100)}%`}</b>
          </Link>
          {r.quality.open_defects > 0 && (
            <span className={r.quality.critical_open ? "text-red-700 dark:text-red-400" : "muted"}>
              {" "}
              · 미해결 결함 {r.quality.open_defects}
              {r.quality.critical_open > 0 && ` (치명 ${r.quality.critical_open})`}
            </span>
          )}
        </p>
      )}
      {(r.deliverables.total > 0 || r.deliverables.missing > 0) && (
        <p className="text-xs">
          <Link href={`/projects/${r.id}?tab=deliverables`} className="hover:text-indigo-600">
            필수 산출물 <b className="tabular-nums">{r.deliverables.required_done}</b>/{r.deliverables.required_total} 승인·제출
          </Link>
          {r.deliverables.overdue > 0 && <span className="text-red-700 dark:text-red-400"> · 제출 지연 {r.deliverables.overdue}</span>}
          {r.deliverables.missing > 0 && <span className="text-red-700 dark:text-red-400"> · 누락 {r.deliverables.missing}</span>}
        </p>
      )}
      <div className="grid grid-cols-3 gap-2 text-center text-xs">
        <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
          <p className="muted">미완료 업무</p>
          <p className="text-base font-semibold tabular-nums">{r.tasks.open}</p>
        </div>
        <div className={cx("rounded-lg p-2", r.tasks.overdue ? "bg-red-50 dark:bg-red-500/10" : "bg-slate-50 dark:bg-slate-800/60")}>
          <p className="muted">기한 지남</p>
          <p className={cx("text-base font-semibold tabular-nums", r.tasks.overdue > 0 && "text-red-700 dark:text-red-400")}>{r.tasks.overdue}</p>
        </div>
        <div className="rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
          <p className="muted">미해결 이슈</p>
          <p className="text-base font-semibold tabular-nums">{r.issues.open}</p>
        </div>
      </div>
      {(r.risk.top.length > 0 || r.issues.repeated_unresolved > 0) && (
        <ul className="space-y-1 text-xs">
          {r.risk.top.map((s) => (
            <li key={s.id} className="flex gap-1.5">
              <Badge className={cx("shrink-0", LEVEL_TONE[s.level as keyof typeof LEVEL_TONE])}>{s.level_label}</Badge>
              <span className="line-clamp-2">{s.summary}</span>
            </li>
          ))}
          {r.issues.repeated_unresolved > 0 && <li className="muted">반복 미해결 이슈 {r.issues.repeated_unresolved}건</li>}
        </ul>
      )}
      <p className="muted mt-auto border-t border-slate-100 pt-2 text-xs dark:border-slate-800">
        {r.latest_meeting ? (
          <>
            최근 회의{" "}
            <Link href={`/meetings/${r.latest_meeting.id}`} className="hover:text-indigo-600">
              {formatDate(r.latest_meeting.date)} {r.latest_meeting.title}
            </Link>
            {r.days_since_latest !== null && ` (${r.days_since_latest}일 전)`}
          </>
        ) : (
          "회의 기록 없음"
        )}
        {r.next_meeting && <> · 다음 회의 {formatDate(r.next_meeting.date)}</>}
      </p>
    </div>
  );
}

function CommonIssuesCard() {
  const { data, error } = useAsync(() => commonIssues(), []);
  if (error) return <Alert title="공통 이슈를 불러오지 못했습니다">{error.message}</Alert>;
  if (!data) return null;
  return (
    <Card title="프로젝트 간 공통 이슈" action={<span className="muted text-xs">진행 중 프로젝트 {data.projects_compared}개 비교</span>}>
      <p className="muted mb-3 text-xs">{data.note}</p>
      {data.groups.length === 0 ? (
        <p className="muted text-sm">두 개 이상의 프로젝트에서 함께 나온 미해결 이슈가 없습니다.</p>
      ) : (
        <ul className="space-y-3">
          {data.groups.map((g) => (
            <li key={g.topic} className="text-sm">
              <p className="font-medium">
                {g.topic} <span className="muted text-xs">· {g.project_count}개 프로젝트</span>
              </p>
              <ul className="mt-1 space-y-0.5 text-xs">
                {g.items.map((i) => (
                  <li key={`${i.project_id}${i.content}`}>
                    <Link href={`/projects/${i.project_id}?tab=issues`} className="font-mono hover:text-indigo-600">
                      {i.project_code}
                    </Link>{" "}
                    {i.content}
                    {i.meeting_date && <span className="muted"> · {formatDate(i.meeting_date)}</span>}
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function PortfolioPage() {
  const [archived, setArchived] = useState(false);
  const { data, error, loading } = useAsync(() => getPortfolio(archived), [archived]);
  const s = data?.summary;
  return (
    <>
      <PageHeader
        title="프로젝트 포트폴리오"
        description="볼 수 있는 모든 프로젝트의 진척·일정·위험을 한 화면에서 비교합니다. 수치는 기록(DB) 기준이며, 프로젝트 인텔리전스 탭과 같은 계산입니다."
        actions={
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} /> 보관 프로젝트 포함
          </label>
        }
      />
      {error && <Alert title="포트폴리오를 불러오지 못했습니다">{error.message}</Alert>}
      {loading && !data && <Loading />}
      {data && s && (
        <>
          <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <Tile icon="folder" label="진행 중 프로젝트" value={s.active} sub={`전체 ${s.projects} · 완료 ${s.completed}`} tone="bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" />
            <Tile icon="alert" label="위험 높음 · 보통" value={`${s.risk_high} · ${s.risk_medium}`} sub="진행 중 프로젝트 기준" tone="bg-red-100 text-red-700 dark:bg-red-500/15 dark:text-red-300" />
            <Tile icon="history" label="기간 대비 뒤처짐" value={s.behind_schedule} sub="완료율이 경과율보다 20%p 이상 낮음" tone="bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300" />
            <Tile icon="tasks" label="기한 지난 업무" value={s.overdue_tasks} sub={`미완료 ${s.open_tasks}건 중`} tone="bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300" />
            <Tile icon="chat" label="미해결 이슈" value={s.open_issues} tone="bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300" />
            <Tile
              icon="check"
              label="평균 업무 완료율"
              value={pct(s.avg_completion_rate)}
              sub={s.rated_projects ? `업무가 있는 ${s.rated_projects}개 프로젝트 단순 평균` : "업무가 있는 프로젝트 없음"}
              tone="bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
            />
          </div>
          {data.projects.length === 0 ? (
            <Card>
              <EmptyState icon="folder" title="볼 수 있는 프로젝트가 없습니다" description="프로젝트를 만들거나, 프로젝트 PM에게 구성원 추가를 요청하세요." />
            </Card>
          ) : (
            <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
              {data.projects.map((r) => (
                <ProjectCard key={r.id} r={r} />
              ))}
            </div>
          )}
          <div className="mt-5">
            <CommonIssuesCard />
          </div>
          <p className="muted mt-4 text-xs">
            위험도는 회의 기록에 규칙을 적용한 결과이고 AI 추정이 아닙니다. 기준일 {formatDate(data.today)}. 정렬: 진행 중 → 위험 높은 순 → 기한 지난 업무 많은 순.
          </p>
        </>
      )}
    </>
  );
}
