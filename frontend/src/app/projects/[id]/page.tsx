"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type ReactNode } from "react";
import { Alert, Badge, Button, Card, EmptyState, LinkButton, Loading, MaybeUnknown } from "@/components/common/ui";
import { PageHeader, Tabs as UITabs } from "@/components/ui";
import { MeetingList } from "@/components/meeting/MeetingList";
import { SourceChip } from "@/components/meeting/SourceChip";
import { ProjectFormDialog, ProjectStatusBadge, RemoveProjectDialog } from "@/components/project/ProjectDialogs";
import { LinkMeetingsDialog } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { DocumentDetailDialog, UploadDocumentDialog } from "@/components/knowledge/DocumentDialogs";
import { DocumentTable, SearchPanel } from "@/components/knowledge/KnowledgeViews";
import { BriefingStatusBadge, NewBriefingDialog } from "@/components/briefing/BriefingDialogs";
import { ProjectFindings } from "@/components/intel/Findings";
import { ProjectRisks } from "@/components/intel/Risks";
import { ProjectIntelligenceTab } from "@/components/intel/ProjectIntelligence";
import { ProjectOrgTab } from "@/components/si/ProjectOrg";
import { ProjectWbsTab } from "@/components/si/Wbs";
import { ProjectRequirementsTab } from "@/components/si/Requirements";
import { ProjectChangeRequestsTab } from "@/components/si/ChangeRequests";
import { ProjectDeliverablesTab } from "@/components/si/Deliverables";
import { ProjectQualityTab } from "@/components/si/Quality";
import { ProjectTraceTab } from "@/components/si/TraceTab";
import { can } from "@/lib/si";
import { getAccess } from "@/services/si";
import { NewReportDialog } from "@/components/report/NewReportDialog";
import { ReportList } from "@/components/report/ReportList";
import { listReports } from "@/services/reports";
import { listBriefings } from "@/services/briefings";
import { listProjectDocuments } from "@/services/knowledge";
import { formatBytes, formatDate } from "@/lib/format";
import { TASK_STATUS_LABEL, isOpenTask } from "@/lib/project";
import { NotFoundError } from "@/services/api";
import { getProject, getProjectDecisions, getProjectIssues, listProjectActionItems, listProjectExports, listProjectMeetings, listProjectMemory } from "@/services/projects";
import type { Project, SourceMeeting, TaskStatus } from "@/types/project";

const TABS = [
  { id: "overview", label: "개요" },
  { id: "intelligence", label: "인텔리전스" },
  { id: "org", label: "조직 · 단계" },
  { id: "wbs", label: "WBS · 일정" },
  { id: "requirements", label: "요구사항" },
  { id: "changes", label: "변경 요청" },
  { id: "deliverables", label: "산출물" },
  { id: "quality", label: "품질" },
  { id: "trace", label: "추적성" },
  { id: "meetings", label: "회의 이력" },
  { id: "decisions", label: "주요 결정사항" },
  { id: "actions", label: "후속 업무" },
  { id: "issues", label: "주요 이슈" },
  { id: "documents", label: "문서" },
  { id: "memory", label: "AI 프로젝트 메모리" },
  { id: "continuity", label: "연속성 분석" },
  { id: "risks", label: "위험 분석" },
  { id: "reports", label: "보고서" },
  { id: "briefings", label: "회의 브리핑" },
] as const;
type Tab = (typeof TABS)[number]["id"];
const TAB_IDS = TABS.map((t) => t.id) as readonly string[];

// DESIGN.md §9.4: 19 tabs become 6 groups with sub-tabs. The ?tab= values stay exactly as before.
const GROUPS: { id: string; label: string; tabs: Tab[] }[] = [
  { id: "overview", label: "개요", tabs: ["overview"] },
  { id: "plan", label: "계획", tabs: ["org", "wbs"] },
  { id: "scope", label: "범위", tabs: ["requirements", "changes", "trace"] },
  { id: "quality", label: "품질 · 산출물", tabs: ["quality", "deliverables"] },
  { id: "records", label: "회의 · 기록", tabs: ["meetings", "decisions", "actions", "issues", "documents", "memory"] },
  { id: "analysis", label: "분석", tabs: ["intelligence", "continuity", "risks", "reports", "briefings"] },
];
const groupOf = (t: Tab) => GROUPS.find((g) => g.tabs.includes(t)) ?? GROUPS[0];
const tabLabel = (t: Tab) => TABS.find((x) => x.id === t)?.label ?? t;

/** Where a past item came from: meeting date + link to its minutes. */
function Source({ s, timestamp }: { s: SourceMeeting; timestamp?: string }) {
  return (
    <Link href={`/meetings/${s.meeting_id}`} className="muted inline-flex items-center gap-1 text-xs hover:text-primary">
      {formatDate(s.meeting_date)} · {s.meeting_title}
      {timestamp && timestamp !== "미확인" && <span className="font-mono">[{timestamp}]</span>}
    </Link>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        {hint && <p className="muted text-xs">{hint}</p>}
      </div>
      {children}
    </div>
  );
}

const DECISION_STATUS_LABEL: Record<string, string> = { ACTIVE: "유효", CHANGED: "변경됨", CANCELLED: "취소", ON_HOLD: "보류", UNKNOWN: "확인 필요" };
const ISSUE_STATUS_LABEL: Record<string, string> = { OPEN: "미해결", IN_PROGRESS: "진행 중", RESOLVED: "해결", ON_HOLD: "보류", UNKNOWN: "확인 필요" };
const CONFIRMED_HINT = "사용자가 승인해 프로젝트 데이터로 확정한 항목입니다.";
const RECORDED_HINT = "연결된 회의의 회의록에 적힌 내용입니다 (AI 작성 · 사용자 검토 대상). 출처를 눌러 원문을 확인하세요.";
const NONE_CONFIRMED = "아직 확정된 항목이 없습니다. 회의록의 AI 제안을 검토·승인하면 여기에 쌓입니다.";

function TaskBadge({ status }: { status: TaskStatus }) {
  const tone = !isOpenTask(status)
    ? "bg-success-subtle text-success-text"
    : status === "DELAYED"
      ? "bg-danger-subtle text-danger-text"
      : status === "UNKNOWN"
        ? "bg-warning-subtle text-warning-text"
        : "bg-surface-muted text-foreground-secondary";
  return <Badge className={tone}>{TASK_STATUS_LABEL[status] ?? status}</Badge>;
}

function Overview({ p }: { p: Project }) {
  const rows: [string, ReactNode][] = [
    ["프로젝트 코드", <span key="c" className="font-mono">{p.project_code}</span>],
    ["고객사 · 관련 조직", p.customer_name || "-"],
    ["담당자", p.manager || "-"],
    ["기간", `${p.start_date ? formatDate(p.start_date) : "-"} ~ ${p.end_date ? formatDate(p.end_date) : "-"}`],
    ["키워드", p.keywords.length ? p.keywords.join(", ") : "-"],
    ...(p.closed_at ? ([["종료", `${formatDate(p.closed_at)}${p.closing_note ? ` · ${p.closing_note}` : ""}`]] as [string, ReactNode][]) : []),
  ];
  return (
    <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
      <Card title="프로젝트 정보">
        {p.description && <p className="mb-4 text-sm whitespace-pre-wrap">{p.description}</p>}
        {p.goal && (
          <div className="mb-4 rounded-lg bg-primary-subtle p-3 text-sm">
            <p className="mb-0.5 text-xs font-semibold text-primary">목표</p>
            <p className="whitespace-pre-wrap">{p.goal}</p>
          </div>
        )}
        {p.scope && (
          <div className="mb-4 rounded-lg bg-surface-muted p-3 text-sm">
            <p className="mb-0.5 text-xs font-semibold">수행 범위</p>
            <p className="whitespace-pre-wrap">{p.scope}</p>
          </div>
        )}
        <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[9rem_1fr]">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="muted">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <Card title="현황">
        <dl className="space-y-3 text-sm">
          <div className="flex justify-between">
            <dt className="muted">회의록</dt>
            <dd className="font-semibold tabular-nums">{p.meeting_count}건</dd>
          </div>
          <div className="flex justify-between">
            <dt className="muted">미완료 업무</dt>
            <dd className="font-semibold tabular-nums text-warning-text">{p.open_action_count}건</dd>
          </div>
          <div className="flex justify-between">
            <dt className="muted">최근 회의</dt>
            <dd>{p.last_meeting_date ? formatDate(p.last_meeting_date) : "-"}</dd>
          </div>
        </dl>
      </Card>
      {p.memo && (
        <Card title="프로젝트 메모" className="lg:col-span-2">
          <p className="muted mb-2 text-xs">사용자가 직접 적은 메모입니다 (AI 분석 결과 아님).</p>
          <p className="text-sm whitespace-pre-wrap">{p.memo}</p>
        </Card>
      )}
    </div>
  );
}

function MeetingsTab({ id, archived, onChanged }: { id: string; archived: boolean; onChanged: () => void }) {
  const { data, error, reload } = useAsync(() => listProjectMeetings(id), [id]);
  const [linking, setLinking] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  if (error) return <Alert title="회의 이력을 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return (
    <div className="space-y-4">
      {archived ? (
        <p className="muted text-xs">보관된 프로젝트에는 회의를 추가할 수 없습니다.</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          <LinkButton href={`/meetings/new?project=${id}`} icon="plus">
            이 프로젝트로 새 회의록
          </LinkButton>
          <Button variant="secondary" icon="folder" onClick={() => setLinking(true)}>
            기존 회의 연결
          </Button>
        </div>
      )}
      {notice && <Alert tone="success">{notice}</Alert>}
      {data.length ? (
        <MeetingList meetings={data} hideProject />
      ) : (
        <EmptyState icon="meetings" title="연결된 회의가 없습니다." description="새 회의록을 만들 때 이 프로젝트를 선택하거나, 기존 회의를 연결하세요." />
      )}
      <LinkMeetingsDialog
        open={linking}
        projectId={id}
        onClose={() => setLinking(false)}
        onLinked={(n) => {
          setLinking(false);
          setNotice(`회의 ${n}건을 연결했습니다.`);
          reload();
          onChanged();
        }}
      />
    </div>
  );
}

function DecisionsTab({ id }: { id: string }) {
  const { data, error } = useAsync(() => getProjectDecisions(id), [id]);
  if (error) return <Alert title="결정사항을 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6">
      <p className="text-sm">
        <Link href={`/decisions?view=threads&project=${id}`} className="text-primary hover:underline">
          결정 흐름 보기 (변경 이력·충돌·확정 여부)
        </Link>
      </p>
      <Section title={`프로젝트 확정 결정 (${data.confirmed.length})`} hint={CONFIRMED_HINT}>
        {data.confirmed.length ? (
          <ul className="space-y-2">
            {/* Current decisions first; a replaced decision shows what replaced it (before → after, rule 4). */}
            {[...data.confirmed]
              .sort((a, b) => Number(a.status !== "ACTIVE") - Number(b.status !== "ACTIVE"))
              .map((d) => {
                const next = data.confirmed.find((x) => x.previous_decision_id === d.id);
                const prev = d.previous_decision_id ? data.confirmed.find((x) => x.id === d.previous_decision_id) : undefined;
                const replaced = d.status !== "ACTIVE";
                return (
                  <li key={d.id} className={`rounded-lg border p-3 text-sm ${replaced ? "border-border opacity-70" : "border-border"}`}>
                    <div className="mb-1 flex flex-wrap items-center gap-2">
                      <Badge className={replaced ? "bg-surface-muted text-foreground-secondary" : "bg-success-subtle text-success-text"}>
                        {DECISION_STATUS_LABEL[d.status] ?? d.status}
                      </Badge>
                      {d.meeting_id && d.meeting_title && d.meeting_date && <SourceChip s={{ meeting_id: d.meeting_id, meeting_title: d.meeting_title, meeting_date: d.meeting_date }} />}
                    </div>
                    <p className={replaced ? "line-through" : ""}>{d.decision_content}</p>
                    {prev && <p className="muted mt-1 text-xs">변경 전: <span className="line-through">{prev.decision_content}</span></p>}
                    {next && <p className="mt-1 text-xs">→ 변경 후: <b>{next.decision_content}</b></p>}
                    {d.evidence && <p className="muted mt-1 text-xs">근거: “{d.evidence}”</p>}
                  </li>
                );
              })}
          </ul>
        ) : (
          <p className="muted text-sm">{NONE_CONFIRMED}</p>
        )}
      </Section>
      <Section title={`회의록에 기록된 결정 (${data.recorded.length})`} hint={RECORDED_HINT}>
        {data.recorded.length ? (
          <ul className="space-y-2">
            {data.recorded.map((d, i) => (
              <li key={`${d.meeting_id}-${i}`} className="rounded-lg border border-border p-3 text-sm">
                <p>{d.content}</p>
                {d.evidence && <p className="muted mt-1 text-xs">근거: “{d.evidence}”</p>}
                <div className="mt-1.5">
                  <Source s={d} timestamp={d.timestamp} />
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted text-sm">연결된 회의록에 결정사항이 없습니다.</p>
        )}
      </Section>
    </div>
  );
}

function ActionsTab({ id }: { id: string }) {
  const { data, error } = useAsync(() => listProjectActionItems(id), [id]);
  const [showClosed, setShowClosed] = useState(false);
  if (error) return <Alert title="후속 업무를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  const rows = showClosed ? data : data.filter((a) => isOpenTask(a.status));
  const closed = data.length - data.filter((a) => isOpenTask(a.status)).length;
  return (
    <div className="space-y-3">
      <label className="muted flex items-center gap-2 text-sm">
        <input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} /> 완료·취소된 업무도 보기 ({closed})
      </label>
      {rows.length ? (
        <div className="-mx-5 overflow-x-auto">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="muted text-left text-xs">
              <tr className="border-b border-border">
                <th className="px-5 py-2 font-medium">업무</th>
                <th className="px-3 py-2 font-medium">담당자</th>
                <th className="px-3 py-2 font-medium">기한</th>
                <th className="px-3 py-2 font-medium">상태</th>
                <th className="px-5 py-2 font-medium">출처</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((a) => (
                <tr key={a.id}>
                  <td className="px-5 py-2.5">{a.task}</td>
                  <td className="px-3 py-2.5 whitespace-nowrap">
                    <MaybeUnknown value={a.assignee} />
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap">
                    <MaybeUnknown value={a.deadline} />
                  </td>
                  <td className="px-3 py-2.5">
                    <TaskBadge status={a.status} />
                  </td>
                  <td className="px-5 py-2.5">
                    <Source s={a} timestamp={a.timestamp} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState icon="tasks" title={data.length ? "미완료 업무가 없습니다." : "후속 업무가 없습니다."} />
      )}
    </div>
  );
}

function IssuesTab({ id }: { id: string }) {
  const { data, error } = useAsync(() => getProjectIssues(id), [id]);
  if (error) return <Alert title="이슈를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  const open = data.recorded.filter((i) => i.kind === "open_issue");
  const checks = data.recorded.filter((i) => i.kind === "next_meeting_check");
  const list = (items: typeof open) =>
    items.length ? (
      <ul className="space-y-2">
        {items.map((i, n) => (
          <li key={`${i.meeting_id}-${n}`} className="rounded-lg border border-border p-3 text-sm">
            <p>{i.content}</p>
            <div className="mt-1.5">
              <Source s={i} />
            </div>
          </li>
        ))}
      </ul>
    ) : (
      <p className="muted text-sm">없습니다.</p>
    );
  return (
    <div className="space-y-6">
      <Section title={`프로젝트 확정 이슈 (${data.confirmed.length})`} hint={CONFIRMED_HINT}>
        {data.confirmed.length ? (
          <ul className="space-y-2">
            {data.confirmed.map((i) => (
              <li key={i.id} className="rounded-lg border border-border p-3 text-sm">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <Badge className={i.status === "RESOLVED" ? "bg-success-subtle text-success-text" : "bg-warning-subtle text-warning-text"}>
                    {ISSUE_STATUS_LABEL[i.status] ?? i.status}
                  </Badge>
                  {i.meeting_id && i.meeting_title && i.meeting_date && <SourceChip s={{ meeting_id: i.meeting_id, meeting_title: i.meeting_title, meeting_date: i.meeting_date }} />}
                </div>
                <p className="font-medium">{i.issue_title}</p>
                {i.issue_description && <p className="muted mt-1">{i.issue_description}</p>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted text-sm">{NONE_CONFIRMED}</p>
        )}
      </Section>
      <Section title={`회의록의 미결 사항 (${open.length})`} hint={RECORDED_HINT}>
        {list(open)}
      </Section>
      <Section title={`다음 회의 확인 사항 (${checks.length})`}>{list(checks)}</Section>
    </div>
  );
}

const MEMORY_GROUPS: [string, string][] = [
  ["DECISION", "결정"],
  ["ISSUE", "이슈"],
  ["ACTION", "업무"],
  ["CHANGE", "변경"],
  ["SUMMARY", "회의 요약"],
  ["NOTE", "메모"],
];

function MemoryTab({ id }: { id: string }) {
  const { data, error } = useAsync(() => listProjectMemory(id), [id]);
  if (error) return <Alert title="프로젝트 메모리를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  const known = new Set(MEMORY_GROUPS.map(([k]) => k));
  const groups = [...MEMORY_GROUPS, ...[...new Set(data.map((m) => m.memory_type))].filter((t) => !known.has(t)).map((t) => [t, t] as [string, string])];
  return (
    <div className="space-y-5">
      <Alert tone="info" title="AI 프로젝트 메모리">
        회의를 거듭하며 쌓이는 프로젝트의 핵심 맥락입니다. AI가 제안한 항목은 사용자가 승인한 뒤에만 여기에 저장되고, 다음 회의록을 만들 때 참고 자료로 쓰입니다. 원본 회의록을 대신하지 않으며, 항목마다 출처 회의가 연결됩니다.
      </Alert>
      {data.length === 0 && <EmptyState icon="cpu" title="아직 저장된 메모리가 없습니다." description="회의 화면의 '프로젝트 메모리' 탭에서 AI 제안을 승인하면 여기에 쌓입니다." />}
      {groups.map(([type, label]) => {
        const items = data.filter((m) => m.memory_type === type);
        if (!items.length) return null;
        return (
          <Section key={type} title={`${label} (${items.length})`}>
            <ul className="space-y-2">
              {items.map((m) => (
                <li key={m.id} className="rounded-lg border border-border p-3 text-sm">
                  <div className="mb-1 flex flex-wrap items-center gap-2">
                    <span className="muted text-xs">중요도 {m.importance}/5 · 승인 {formatDate(m.created_at)}</span>
                    {m.source_meeting_id && m.meeting_title && m.meeting_date && (
                      <SourceChip s={{ meeting_id: m.source_meeting_id, meeting_title: m.meeting_title, meeting_date: m.meeting_date }} />
                    )}
                  </div>
                  <p className="whitespace-pre-wrap">{m.memory_content}</p>
                </li>
              ))}
            </ul>
          </Section>
        );
      })}
    </div>
  );
}

function DocumentsTab({ id }: { id: string }) {
  const { data, error } = useAsync(() => listProjectExports(id), [id]);
  if (error) return <Alert title="문서를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;
  return (
    <div className="space-y-5">
      <Section title={`회의록 문서 (${data.length})`} hint="이 프로젝트 회의에서 만든 DOCX 회의록입니다.">
        {data.length ? (
          <ul className="divide-y divide-border">
            {data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                <div className="min-w-0">
                  <a href={`/api/documents/${d.id}/download`} className="font-medium hover:text-primary">
                    {d.filename}
                  </a>
                  <p className="muted text-xs">
                    {formatBytes(d.size_bytes)} · 생성 {formatDate(d.created_at)}
                  </p>
                </div>
                <SourceChip s={d} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted text-sm">아직 만든 회의록 문서가 없습니다. 회의 화면의 &lsquo;문서 · 이메일&rsquo; 탭에서 DOCX를 만들 수 있습니다.</p>
        )}
      </Section>
      <WorkDocuments id={id} />
    </div>
  );
}

/** Uploaded work documents of this project (PHASE F) + search within the project. */
function WorkDocuments({ id }: { id: string }) {
  const { data, error, setData, reload } = useAsync(() => listProjectDocuments(id), [id], {
    pollMs: 2000,
    shouldPoll: (d) => !!d?.some((x) => x.text_status === "PENDING"),
  });
  const [uploading, setUploading] = useState(false);
  const [open, setOpen] = useState<{ id: string; chunk?: string } | null>(null);
  const [searching, setSearching] = useState(false);
  return (
    <>
      <Section title={`업무 문서${data ? ` (${data.length})` : ""}`} hint="PDF·DOCX·XLSX·PPTX·TXT·MD. 이 프로젝트 안에서만 검색됩니다.">
        <div className="mb-3 flex flex-wrap gap-2">
          <Button icon="upload" onClick={() => setUploading(true)}>
            문서 등록
          </Button>
          <Button variant="secondary" icon="search" onClick={() => setSearching((v) => !v)}>
            {searching ? "검색 닫기" : "문서·회의 검색"}
          </Button>
        </div>
        {searching && (
          <div className="mb-4 rounded-lg border border-border p-4">
            <SearchPanel projectId={id} onOpenDocument={(doc, chunk) => setOpen({ id: doc, chunk })} />
          </div>
        )}
        {error && <Alert title="업무 문서를 불러오지 못했습니다.">{error.message}</Alert>}
        {!data && !error && <Loading />}
        {data && (
          <DocumentTable
            docs={data}
            onOpen={(doc) => setOpen({ id: doc })}
            onChanged={(d) => {
              setData(data.map((x) => (x.id === d.id ? { ...x, ...d } : x)));
              if (d.text_status === "PENDING") reload();
            }}
            onRemoved={(doc) => setData(data.filter((x) => x.id !== doc))}
          />
        )}
      </Section>
      <UploadDocumentDialog
        open={uploading}
        projectId={id}
        onClose={() => setUploading(false)}
        onUploaded={() => {
          setUploading(false);
          reload();
        }}
      />
      <DocumentDetailDialog id={open?.id ?? null} focusChunk={open?.chunk} onClose={() => setOpen(null)} onChanged={() => reload()} />
    </>
  );
}

/** Reports about this project (its own + multi-project reports that include it). */
function ReportsTab({ id }: { id: string }) {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const { data, error } = useAsync(() => listReports({ project: id }), [id], {
    pollMs: 2500,
    shouldPoll: (d) => !!d?.some((r) => r.generation === "PENDING"),
  });
  return (
    <Section title={`보고서${data ? ` (${data.length})` : ""}`} hint="이 프로젝트의 회의록·업무·결정·이슈·문서 기록으로 만든 보고서입니다.">
      <div className="mb-3 flex flex-wrap gap-2">
        <Button icon="plus" onClick={() => setCreating(true)}>
          새 보고서
        </Button>
        <LinkButton href={`/emails?project=${id}`} variant="secondary" icon="mail">
          진행 현황 메일
        </LinkButton>
      </div>
      {error && <Alert title="보고서를 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && <ReportList reports={data} showProject={false} />}
      <NewReportDialog open={creating} projectId={id} onClose={() => setCreating(false)} onCreated={(r) => (setCreating(false), router.push(`/reports/${r.id}`))} />
    </Section>
  );
}

function BriefingsTab({ id }: { id: string }) {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const { data, error } = useAsync(() => listBriefings(id), [id], {
    pollMs: 2500,
    shouldPoll: (d) => !!d?.some((b) => b.status === "PENDING"),
  });
  return (
    <Section title={`회의 사전 브리핑${data ? ` (${data.length})` : ""}`} hint="다가오는 회의 전에, 그 날짜 이전의 이 프로젝트 기록만으로 만든 준비 자료입니다.">
      <div className="mb-3">
        <Button icon="plus" onClick={() => setCreating(true)}>
          새 브리핑
        </Button>
      </div>
      {error && <Alert title="브리핑을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && data.length === 0 && <p className="muted text-sm">아직 만든 브리핑이 없습니다.</p>}
      {data && data.length > 0 && (
        <ul className="divide-y divide-border">
          {data.map((b) => (
            <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
              <div className="min-w-0">
                <Link href={`/briefings/${b.id}`} className="font-medium hover:text-primary">
                  {b.scheduled_date ?? "날짜 미정"} 회의 브리핑{b.meeting_title ? ` · ${b.meeting_title}` : ""}
                </Link>
                <p className="muted truncate text-xs">
                  {b.agenda.length ? `안건: ${b.agenda.join(", ")}` : "안건 없음"} · {formatDate(b.created_at)} 작성
                </p>
              </div>
              <BriefingStatusBadge b={b} />
            </li>
          ))}
        </ul>
      )}
      <NewBriefingDialog open={creating} projectId={id} onClose={() => setCreating(false)} onCreated={(b) => (setCreating(false), router.push(`/briefings/${b.id}`))} />
    </Section>
  );
}

function ProjectDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const initial = search.get("tab");
  const [tab, setTab] = useState<Tab>(TAB_IDS.includes(initial ?? "") ? (initial as Tab) : "overview");
  const [editing, setEditing] = useState(false);
  const [removing, setRemoving] = useState(false);
  const { data: p, error, loading, setData } = useAsync(() => getProject(id), [id]);
  const access = useAsync(() => getAccess(id), [id]); // SI-C: hide what the project role does not allow
  const perms = access.data?.permissions;

  if (error instanceof NotFoundError)
    return <EmptyState icon="alert" title="프로젝트를 찾을 수 없습니다." description="삭제되었거나 잘못된 주소입니다." action={<LinkButton href="/projects" variant="secondary">목록으로</LinkButton>} />;
  if (error) return <Alert title="프로젝트를 불러오지 못했습니다.">{error.message}</Alert>;
  if (loading && !p) return <Loading />;
  if (!p) return null;

  const change = (t: Tab) => {
    setTab(t);
    router.replace(`/projects/${id}?tab=${t}`, { scroll: false });
  };

  return (
    <>
      <PageHeader
        back={{ href: "/projects", label: "프로젝트 목록" }}
        title={p.name}
        meta={
          <>
            <span className="rounded-xs border border-border px-1.5 font-mono text-caption text-muted-foreground">{p.project_code}</span>
            <ProjectStatusBadge status={p.status} />
          </>
        }
        description={[p.customer_name, p.start_date && p.end_date ? `${formatDate(p.start_date)} – ${formatDate(p.end_date)}` : null].filter(Boolean).join(" · ") || undefined}
        className="mb-4"
        actions={
          can(perms, "project.edit") ? (
            <>
              <Button variant="secondary" icon="edit" onClick={() => setEditing(true)}>
                수정
              </Button>
              <Button variant="secondary" icon="trash" onClick={() => setRemoving(true)}>
                보관 · 삭제
              </Button>
            </>
          ) : undefined
        }
      />
      <UITabs
        label="프로젝트 영역"
        tabs={GROUPS.map((g) => ({
          id: g.id,
          label: g.label,
          count: g.id === "records" ? p.open_action_count || undefined : undefined,
        }))}
        value={groupOf(tab).id}
        onChange={(gid) => change((GROUPS.find((g) => g.id === gid) ?? GROUPS[0]).tabs[0])}
      />
      {groupOf(tab).tabs.length > 1 && (
        <UITabs
          variant="segmented"
          label={`${groupOf(tab).label} 세부`}
          className="mt-3"
          tabs={groupOf(tab).tabs.map((t) => ({
            id: t,
            label: tabLabel(t),
            count: t === "meetings" ? p.meeting_count : t === "actions" ? p.open_action_count : undefined,
          }))}
          value={tab}
          onChange={change}
        />
      )}
      <div className="mt-5">
        {tab === "overview" && <Overview p={p} />}
        {tab === "intelligence" && <ProjectIntelligenceTab projectId={id} />}
        {tab === "org" && <ProjectOrgTab p={p} onChanged={() => void getProject(id).then(setData)} />}
        {tab === "wbs" && <ProjectWbsTab projectId={id} />}
        {tab === "requirements" && <ProjectRequirementsTab projectId={id} />}
        {tab === "changes" && <ProjectChangeRequestsTab projectId={id} />}
        {tab === "deliverables" && <ProjectDeliverablesTab projectId={id} />}
        {tab === "quality" && <ProjectQualityTab projectId={id} />}
        {tab === "trace" && <ProjectTraceTab projectId={id} />}
        {!["overview", "intelligence", "org", "wbs", "requirements", "changes", "deliverables", "quality", "trace"].includes(tab) && (
          <Card>
            {tab === "meetings" && <MeetingsTab id={id} archived={p.status === "ARCHIVED"} onChanged={() => void getProject(id).then(setData)} />}
            {tab === "decisions" && <DecisionsTab id={id} />}
            {tab === "actions" && <ActionsTab id={id} />}
            {tab === "issues" && <IssuesTab id={id} />}
            {tab === "documents" && <DocumentsTab id={id} />}
            {tab === "memory" && <MemoryTab id={id} />}
            {tab === "reports" && <ReportsTab id={id} />}
            {tab === "briefings" && <BriefingsTab id={id} />}
            {tab === "continuity" && <ProjectFindings projectId={id} />}
            {tab === "risks" && <ProjectRisks projectId={id} />}
          </Card>
        )}
      </div>
      <ProjectFormDialog
        open={editing}
        project={p}
        onClose={() => setEditing(false)}
        onSaved={(np) => {
          setData(np);
          setEditing(false);
        }}
      />
      <RemoveProjectDialog
        open={removing}
        project={p}
        onClose={() => setRemoving(false)}
        onDone={(kind) => {
          setRemoving(false);
          if (kind === "deleted") router.push("/projects");
          else void getProject(id).then(setData);
        }}
      />
    </>
  );
}

export default function ProjectDetailPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ProjectDetail />
    </Suspense>
  );
}
