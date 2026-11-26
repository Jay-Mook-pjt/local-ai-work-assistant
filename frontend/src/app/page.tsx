"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Icon, type IconName } from "@/components/common/Icon";
import {
  ActionStatusBadge,
  Alert,
  Badge,
  Card,
  EmptyState,
  JobStatusBadge,
  LinkButton,
  Loading,
  MaybeUnknown,
  PageHeader,
  ProgressBar,
  cx,
} from "@/components/common/ui";
import { MeetingList } from "@/components/meeting/MeetingList";
import { useAsync } from "@/hooks/useAsync";
import { PROJECT_STATUS_KO, completionRate, progressSegments } from "@/lib/dashboard";
import { formatBytes, formatDate, formatDateTime } from "@/lib/format";
import { getDashboard } from "@/services/meetings";
import type { DashboardOverview } from "@/types/meeting";

const SEG_COLOR = { done: "bg-emerald-500", in_progress: "bg-indigo-500", todo: "bg-slate-300 dark:bg-slate-600", overdue: "bg-red-500" } as const;
const SEVERITY_KO: Record<string, string> = { CRITICAL: "심각", HIGH: "높음", MEDIUM: "보통", LOW: "낮음" };

function Stat({ icon, label, value, tone, href, sub }: { icon: IconName; label: string; value: number; tone: string; href?: string; sub?: string }) {
  const body = (
    <div className="card flex h-full items-center gap-4 p-4">
      <div className={`rounded-lg p-2.5 ${tone}`}>
        <Icon name={icon} className="h-5 w-5" />
      </div>
      <div className="min-w-0">
        <p className="muted text-xs">{label}</p>
        <p className="text-2xl font-bold tabular-nums">{value}</p>
        {sub && <p className="muted truncate text-[11px]">{sub}</p>}
      </div>
    </div>
  );
  return href ? (
    <Link href={href} className="block hover:opacity-85">
      {body}
    </Link>
  ) : (
    body
  );
}

function More({ href, label = "전체 보기" }: { href: string; label?: string }) {
  return (
    <Link href={href} className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400">
      {label}
    </Link>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="muted py-4 text-center text-sm">{children}</p>;
}

/** Per-project task progress as stacked bars (text labels too, so it reads without colour). */
function ProjectProgressCard({ o }: { o: DashboardOverview }) {
  return (
    <Card title="프로젝트별 업무 진행" action={<More href="/projects" />}>
      {o.project_progress.length ? (
        <div className="space-y-4">
          <div className="muted flex flex-wrap gap-3 text-[11px]">
            {(["done", "in_progress", "todo", "overdue"] as const).map((k) => (
              <span key={k} className="flex items-center gap-1">
                <span className={cx("h-2 w-2 rounded-sm", SEG_COLOR[k])} />
                {{ done: "완료", in_progress: "진행 중", todo: "대기·보류", overdue: "지연" }[k]}
              </span>
            ))}
          </div>
          <ul className="space-y-3">
            {o.project_progress.map((p) => {
              const segs = progressSegments(p);
              return (
                <li key={p.id}>
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-sm">
                    <Link href={`/projects/${p.id}`} className="min-w-0 truncate font-medium hover:text-indigo-600 dark:hover:text-indigo-400">
                      {p.name}
                    </Link>
                    <span className="muted text-xs">
                      {PROJECT_STATUS_KO[p.status] ?? p.status} · 업무 {p.tasks_total}건 · 완료율 {completionRate(p)}%
                    </span>
                  </div>
                  <div
                    className="mt-1 flex h-2.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"
                    role="img"
                    aria-label={segs.length ? segs.map((s) => `${s.label} ${s.count}건`).join(", ") : "업무 없음"}
                  >
                    {segs.map((s) => (
                      <span key={s.key} className={SEG_COLOR[s.key]} style={{ width: `${s.pct}%` }} />
                    ))}
                  </div>
                  <p className="muted mt-1 text-[11px]">
                    {segs.map((s) => `${s.label} ${s.count}`).join(" · ") || "업무 없음"}
                    {p.tasks_overdue > 0 && (
                      <Link href={`/tasks?project=${p.id}&overdue=1`} className="ml-1 text-red-600 hover:underline dark:text-red-400">
                        지연 업무 보기
                      </Link>
                    )}
                    {" · "}회의 {p.meetings}건{p.last_meeting_date && ` (최근 ${formatDate(p.last_meeting_date)})`} · 미결 이슈 {p.open_issues}
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
        <EmptyState icon="folder" title="진행 중인 프로젝트가 없습니다." action={<LinkButton href="/projects" icon="plus">프로젝트 만들기</LinkButton>} />
      )}
    </Card>
  );
}

function WeekCard({ o }: { o: DashboardOverview }) {
  const w = o.week;
  const rows: [string, number, string?][] = [
    ["회의", w.meetings, "/meetings"],
    ["새로 나온 업무", w.tasks_raised, "/tasks"],
    ["완료 처리한 업무", w.tasks_completed, "/tasks"],
    ["이번 주 마감 예정", w.tasks_due, "/tasks"],
    ["회의 결정사항", w.decisions, "/decisions"],
  ];
  return (
    <Card title={`이번 주 업무 요약 (${formatDate(w.start)} ~ ${formatDate(w.end)})`}>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-2">
        {rows.map(([label, n, href]) => (
          <div key={label} className="rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
            <dt className="muted text-xs">{label}</dt>
            <dd className="text-lg font-semibold tabular-nums">{href ? <Link href={href} className="hover:text-indigo-600">{n}</Link> : n}</dd>
          </div>
        ))}
      </dl>
      <h3 className="mt-4 mb-1.5 text-xs font-semibold">이번 주 회의</h3>
      {o.this_week_meetings.length ? (
        <ul className="space-y-1 text-sm">
          {o.this_week_meetings.map((m) => (
            <li key={m.id} className="truncate">
              <span className="muted tabular-nums">{formatDate(m.meeting_date)}</span>{" "}
              <Link href={`/meetings/${m.id}`} className="hover:text-indigo-600 dark:hover:text-indigo-400">
                {m.title}
              </Link>
              {m.project_name && <span className="muted text-xs"> · {m.project_name}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted text-sm">이번 주 회의가 없습니다.</p>
      )}
    </Card>
  );
}

function PendingBar({ o }: { o: DashboardOverview }) {
  const items: [number, string, string][] = [
    [o.pending.workflow_steps, "승인·확인을 기다리는 워크플로 단계", "/workflow"],
    [o.pending.draft_reports, "검토가 필요한 보고서 초안", "/reports?status=DRAFT"],
    [o.pending.failed_workflows, "멈춘(실패) 워크플로", "/workflow"],
  ];
  const shown = items.filter(([n]) => n > 0);
  if (!shown.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {shown.map(([n, label, href]) => (
        <Link
          key={label}
          href={href}
          className="inline-flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 hover:bg-amber-100 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
        >
          <Icon name="alert" className="h-4 w-4" />
          {label} <strong className="tabular-nums">{n}</strong>
        </Link>
      ))}
    </div>
  );
}

export default function DashboardPage() {
  const { data, error, loading } = useAsync(getDashboard, [], {
    pollMs: 3000,
    shouldPoll: (d) => !!d && d.processing > 0,
  });
  const o = data?.overview;

  return (
    <>
      <PageHeader
        title="대시보드"
        description="프로젝트·회의·업무·결정·이슈·보고서 현황을 한눈에 봅니다. 숫자를 누르면 해당 화면으로 이동합니다."
        actions={
          <>
            <LinkButton href="/assistant" variant="secondary" icon="chat">
              AI에게 묻기
            </LinkButton>
            <LinkButton href="/meetings/new" icon="plus">
              새 회의록 생성
            </LinkButton>
          </>
        }
      />
      {error && <Alert title="데이터를 불러오지 못했습니다.">{error.message}</Alert>}
      {loading && !data && <Loading />}
      {data && (
        <div className="space-y-6">
          {o && <PendingBar o={o} />}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <Stat icon="folder" label="전체 프로젝트" value={o?.projects.total ?? 0} sub={o ? `진행 중 ${o.projects.in_progress}` : undefined} href="/projects"
              tone="bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300" />
            <Stat icon="meetings" label="이번 주 회의" value={o?.week.meetings ?? 0} sub={`이번 달 ${data.meetings_this_month} · 전체 ${data.total_meetings}`} href="/meetings"
              tone="bg-sky-50 text-sky-600 dark:bg-sky-500/15 dark:text-sky-300" />
            <Stat icon="tasks" label="미완료 업무" value={data.open_action_items} href="/tasks" tone="bg-emerald-50 text-emerald-600 dark:bg-emerald-500/15 dark:text-emerald-300" />
            <Stat icon="alert" label="지연 업무" value={o?.overdue_tasks ?? 0} href="/tasks?overdue=1"
              tone={o?.overdue_tasks ? "bg-red-50 text-red-600 dark:bg-red-500/15 dark:text-red-300" : "bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400"} />
            <Stat icon="check" label="검토할 보고서 초안" value={o?.pending.draft_reports ?? 0} href="/reports?status=DRAFT" tone="bg-violet-50 text-violet-600 dark:bg-violet-500/15 dark:text-violet-300" />
            <Stat icon="cpu" label="AI 처리 중" value={data.processing} tone="bg-amber-50 text-amber-600 dark:bg-amber-500/15 dark:text-amber-300" />
          </div>

          {o && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
              <div className="xl:col-span-2">
                <ProjectProgressCard o={o} />
              </div>
              <WeekCard o={o} />
            </div>
          )}

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
            <Card className="xl:col-span-2" title="최근 회의" action={<More href="/meetings" />}>
              {data.recent_meetings.length ? (
                <MeetingList meetings={data.recent_meetings} compact />
              ) : (
                <EmptyState icon="meetings" title="아직 회의가 없습니다." action={<LinkButton href="/meetings/new" icon="plus">첫 회의록 만들기</LinkButton>} />
              )}
            </Card>
            <Card title="AI 처리 상태">
              {data.active_jobs.length ? (
                <ul className="space-y-4">
                  {data.active_jobs.map((j) => (
                    <li key={j.id}>
                      <Link href={`/meetings/${j.meeting_id}`} className="block space-y-1.5 hover:opacity-80">
                        <div className="flex items-center justify-between gap-2">
                          <p className="truncate text-sm font-medium">{j.meeting_title}</p>
                          <JobStatusBadge status={j.status} />
                        </div>
                        <ProgressBar value={j.progress} failed={j.status === "FAILED"} />
                        <p className={`text-xs ${j.status === "FAILED" ? "text-red-600 dark:text-red-400" : "muted"}`}>{j.error ?? j.message}</p>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState icon="check" title="처리 중인 작업이 없습니다." />
              )}
            </Card>
          </div>

          {o && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
              <Card title={`지연 업무 (${o.overdue_tasks})`} action={<More href="/tasks?overdue=1" />}>
                {o.overdue.length ? (
                  <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                    {o.overdue.map((t) => (
                      <li key={t.id} className="py-2.5 text-sm">
                        <p className="font-medium break-words">{t.task}</p>
                        <p className="muted mt-0.5 text-xs">
                          담당 <MaybeUnknown value={t.assignee} /> · 마감 {t.due_date ? formatDate(t.due_date) : <MaybeUnknown value={t.deadline} />}
                          {t.project_name && ` · ${t.project_name}`} ·{" "}
                          <Link href={`/meetings/${t.meeting_id}`} className="text-indigo-600 hover:underline dark:text-indigo-400">
                            {t.meeting_title}
                          </Link>
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty>지연된 업무가 없습니다.</Empty>
                )}
              </Card>
              <Card title="미완료 업무 (최근)" action={<More href="/tasks" />}>
                {data.recent_action_items.length ? (
                  <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                    {data.recent_action_items.map((a) => (
                      <li key={`${a.meeting_id}-${a.id}`} className="flex items-start gap-3 py-2.5">
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium break-words">{a.task}</p>
                          <p className="muted mt-0.5 text-xs">
                            담당 <MaybeUnknown value={a.assignee} /> · 기한 <MaybeUnknown value={a.deadline} /> ·{" "}
                            <Link href={`/meetings/${a.meeting_id}`} className="text-indigo-600 hover:underline dark:text-indigo-400">
                              {a.meeting_title}
                            </Link>
                          </p>
                        </div>
                        <ActionStatusBadge status={a.status} />
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty>미완료 업무가 없습니다.</Empty>
                )}
              </Card>
            </div>
          )}

          {o && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
              <Card title="최근 결정사항" action={<More href="/decisions" />}>
                {o.recent_decisions.length ? (
                  <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                    {o.recent_decisions.map((d, i) => (
                      <li key={i} className="py-2.5 text-sm">
                        <p className="break-words">{d.content}</p>
                        <p className="muted mt-0.5 text-xs">
                          {d.kind === "CONFIRMED" ? "확정 결정" : "회의록 기록"}
                          {d.project_name && ` · ${d.project_name}`}
                          {d.meeting_id && (
                            <>
                              {" · "}
                              <Link href={`/meetings/${d.meeting_id}`} className="text-indigo-600 hover:underline dark:text-indigo-400">
                                {d.meeting_date && formatDate(d.meeting_date)} {d.meeting_title}
                              </Link>
                            </>
                          )}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty>결정사항이 없습니다.</Empty>
                )}
              </Card>
              <Card title="주요 프로젝트 이슈" action={<More href="/issues" />}>
                {o.key_issues.length ? (
                  <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                    {o.key_issues.map((x, i) => (
                      <li key={i} className="py-2.5 text-sm">
                        <p className="flex flex-wrap items-center gap-1.5 break-words">
                          {x.severity && (
                            <Badge className={x.severity === "CRITICAL" || x.severity === "HIGH" ? "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300" : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"}>
                              {SEVERITY_KO[x.severity] ?? x.severity}
                            </Badge>
                          )}
                          {x.content}
                        </p>
                        <p className="muted mt-0.5 text-xs">
                          {x.kind === "CONFIRMED" ? "확정 이슈" : "회의록 미결 사항"}
                          {x.project_name && ` · ${x.project_name}`}
                          {x.meeting_id && (
                            <>
                              {" · "}
                              <Link href={`/meetings/${x.meeting_id}`} className="text-indigo-600 hover:underline dark:text-indigo-400">
                                {x.meeting_date && formatDate(x.meeting_date)} {x.meeting_title}
                              </Link>
                            </>
                          )}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty>미결 이슈가 없습니다.</Empty>
                )}
              </Card>
            </div>
          )}

          <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
            {o && (
              <Card title="최근 생성된 보고서" action={<More href="/reports" />}>
                {o.recent_reports.length ? (
                  <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                    {o.recent_reports.map((r) => (
                      <li key={r.id} className="flex items-center justify-between gap-2 py-2.5 text-sm">
                        <div className="min-w-0">
                          <Link href={`/reports/${r.id}`} className="block truncate font-medium hover:text-indigo-600 dark:hover:text-indigo-400">
                            {r.title}
                          </Link>
                          <p className="muted text-xs">
                            {r.kind_label}
                            {r.current_version > 0 && ` · v${r.current_version}`} · {formatDateTime(r.updated_at)}
                          </p>
                        </div>
                        <Badge
                          className={
                            r.status === "FINAL"
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300"
                              : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          }
                        >
                          {r.generation === "PENDING" ? "작성 중" : r.status === "FINAL" ? "확정" : "초안"}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <Empty>아직 보고서가 없습니다.</Empty>
                )}
              </Card>
            )}
            <Card title="최근 생성된 회의록 문서">
              {data.recent_documents.length ? (
                <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                  {data.recent_documents.map((d) => (
                    <li key={d.filename}>
                      <Link href={`/meetings/${d.meeting_id}?tab=documents`} className="flex items-center gap-3 py-2.5 hover:opacity-80">
                        <div className="rounded-lg bg-sky-50 p-2 text-sky-600 dark:bg-sky-500/15 dark:text-sky-300">
                          <Icon name="file" className="h-4 w-4" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-sm font-medium">{d.filename}</p>
                          <p className="muted text-xs">
                            {formatDateTime(d.created_at)} · {formatBytes(d.size_bytes)}
                          </p>
                        </div>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>생성된 문서가 없습니다.</Empty>
              )}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
