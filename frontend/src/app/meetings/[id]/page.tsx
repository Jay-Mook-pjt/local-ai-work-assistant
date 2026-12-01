"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { FolderKanban, MoreHorizontal, Pencil, RefreshCw, Trash2, Workflow } from "lucide-react";
import { MinutesEditor } from "@/components/editor/MinutesEditor";
import { Alert, Card, ConfirmDialog, EmptyState, JobStatusBadge, LinkButton, Loading } from "@/components/common/ui";
import {
  Button as UIButton,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  IconButton,
  PageHeader,
  ProvenanceTag,
  Tabs,
  notify,
} from "@/components/ui";
import { EmailPanel } from "@/components/meeting/EmailPanel";
import { JobProgress } from "@/components/meeting/JobProgress";
import { MinutesView } from "@/components/meeting/MinutesView";
import { ReanalyzeDialog } from "@/components/meeting/ReanalyzeDialog";
import { SpeakerPanel } from "@/components/meeting/SpeakerPanel";
import { TranscriptView } from "@/components/meeting/TranscriptView";
import { MeetingProjectDialog } from "@/components/project/ProjectPicker";
import { ContinuityView } from "@/components/meeting/ContinuityView";
import { MeetingBriefingCard } from "@/components/briefing/BriefingDialogs";
import { MeetingFindingsCard } from "@/components/intel/Findings";
import { MeetingCandidatesCard } from "@/components/si/MeetingCandidates";
import { HistoricalContextCard, ProjectMemoryPanel } from "@/components/project/ProjectMemoryPanel";
import { useAsync } from "@/hooks/useAsync";
import { formatBytes, formatDate, formatDateTime, formatDuration, isProcessing } from "@/lib/format";
import {
  NotFoundError,
  deleteMeeting,
  getJob,
  getMeeting,
  getMinutes,
  getTranscript,
  listDocuments,
  listEmailHistory,
  analyzeMeeting,
  updateMinutes,
} from "@/services/meetings";
import type { MeetingMinutes } from "@/types/meeting";

type Tab = "minutes" | "project" | "transcript" | "documents" | "info";
const TAB_IDS: Tab[] = ["minutes", "project", "transcript", "documents", "info"];

async function loadBundle(id: string) {
  const meeting = await getMeeting(id);
  const [job, transcript, minutes, documents, emails] = await Promise.all([
    meeting.latest_job_id ? getJob(meeting.latest_job_id) : Promise.resolve(null),
    getTranscript(id),
    getMinutes(id),
    listDocuments(id),
    listEmailHistory(id),
  ]);
  return { meeting, job, transcript, minutes, documents, emails };
}

function MeetingDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const search = useSearchParams();
  const initialTab = search.get("tab");
  // ?ts=HH:MM:SS (e.g. from a search result) opens the transcript at that moment.
  const initialTs = search.get("ts");
  const [tab, setTab] = useState<Tab>(TAB_IDS.includes(initialTab as Tab) ? (initialTab as Tab) : initialTs ? "transcript" : "minutes");
  const [editing, setEditing] = useState(false);
  const [focusTs, setFocusTs] = useState<string | null>(initialTs && /^\d{2}:\d{2}:\d{2}$/.test(initialTs) ? initialTs : null);
  const [retrying, setRetrying] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [reanalyze, setReanalyze] = useState(false);
  const [projectDialog, setProjectDialog] = useState(false);

  const { data, error, loading, reload, setData } = useAsync(() => loadBundle(id), [id], {
    pollMs: 2000,
    shouldPoll: (d) => !!d && isProcessing(d.meeting.status),
  });

  if (error instanceof NotFoundError)
    return <EmptyState icon="alert" title="회의를 찾을 수 없습니다." description="삭제되었거나 잘못된 주소입니다." action={<LinkButton href="/meetings" variant="secondary">목록으로</LinkButton>} />;
  if (error) return <Alert title="회의 정보를 불러오지 못했습니다.">{error.message}</Alert>;
  if (loading && !data) return <Loading />;
  if (!data) return null;

  const { meeting, job, transcript, minutes, documents, emails } = data;

  const jump = (ts: string) => {
    setFocusTs(ts);
    setTab("transcript");
  };

  const save = async (m: MeetingMinutes) => {
    const saved = await updateMinutes(meeting.id, m);
    setData({ ...data, minutes: saved });
    setEditing(false);
    notify.success("회의록을 저장했습니다.");
  };

  const retry = async () => {
    setRetrying(true);
    setActionError(null);
    try {
      await analyzeMeeting(meeting.id, { llm_model: job?.llm_model ?? undefined });
      reload();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setRetrying(false);
    }
  };

  const remove = async () => {
    setDeleting(true);
    try {
      await deleteMeeting(meeting.id);
      router.replace("/meetings");
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      setDeleting(false);
      setConfirmDelete(false);
    }
  };

  return (
    <>
      <PageHeader
        back={{ href: "/meetings", label: "회의록" }}
        title={meeting.title}
        meta={
          <>
            <JobStatusBadge status={meeting.status} />
            {meeting.project ? (
              <Link
                href={`/projects/${meeting.project.id}`}
                className="inline-flex h-5 items-center gap-1 rounded-xs border border-border-strong px-1.5 text-caption text-foreground-secondary hover:border-primary hover:text-primary"
                title="프로젝트로 이동"
              >
                <FolderKanban className="size-3" aria-hidden />
                <span className="font-mono">{meeting.project.project_code}</span> {meeting.project.name}
              </Link>
            ) : (
              <span className="inline-flex h-5 items-center rounded-xs bg-surface-muted px-1.5 text-caption text-muted-foreground">프로젝트 미지정</span>
            )}
            <button type="button" onClick={() => setProjectDialog(true)} className="text-caption font-medium text-primary hover:underline">
              {meeting.project ? "변경" : "프로젝트 연결"}
            </button>
          </>
        }
        description={[formatDate(meeting.meeting_date), meeting.audio ? formatDuration(meeting.audio.duration_seconds) : null, meeting.attendees.join(", ") || null].filter(Boolean).join(" · ")}
        actions={
          <>
            {meeting.audio && !isProcessing(meeting.status) && (
              <UIButton onClick={() => setReanalyze(true)}>
                <RefreshCw />
                다시 분석
              </UIButton>
            )}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <IconButton label="회의 메뉴" variant="secondary">
                  <MoreHorizontal />
                </IconButton>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem asChild>
                  <Link href={`/workflow?meeting=${meeting.id}`}>
                    <Workflow />
                    워크플로로 진행
                  </Link>
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setProjectDialog(true)}>
                  <FolderKanban />
                  {meeting.project ? "프로젝트 변경" : "프로젝트 연결"}
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem danger onSelect={() => setConfirmDelete(true)}>
                  <Trash2 />
                  회의 삭제
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </>
        }
      />

      <MeetingProjectDialog
        open={projectDialog}
        meeting={meeting}
        onClose={() => setProjectDialog(false)}
        onSaved={(m) => {
          setData({ ...data, meeting: m });
          setProjectDialog(false);
          notify.success(m.project ? `프로젝트 "${m.project.name}"에 연결했습니다.` : "프로젝트 연결을 해제했습니다.");
        }}
      />

      {actionError && (
        <div className="mb-4">
          <Alert title={actionError} />
        </div>
      )}

      {job && job.status !== "COMPLETED" && (
        <div className="mb-6">
          <JobProgress job={job} onRetry={retry} retrying={retrying} />
        </div>
      )}

      <Tabs<Tab>
        label="회의 영역"
        value={tab}
        onChange={(t) => {
          setTab(t);
          setEditing(false);
        }}
        tabs={[
          { id: "minutes", label: "회의록" },
          ...(meeting.project ? [{ id: "project" as Tab, label: "프로젝트 메모리" }] : []),
          { id: "transcript", label: "전사문", count: transcript?.segments.length },
          { id: "documents", label: "문서 · 이메일" },
          { id: "info", label: "회의 정보" },
        ]}
      />

      <div className="mt-6">
        {tab === "minutes" &&
          (minutes ? (
            <div className="space-y-6">
              {minutes.continuity_analysis && !editing && <ContinuityView meetingId={meeting.id} minutes={minutes} onJump={jump} />}
              <Card
                title={
                  editing ? (
                    "회의록 편집"
                  ) : (
                    <span className="flex flex-wrap items-center gap-2">
                      회의록
                      {/* DESIGN.md §2.3: AI output is marked as such until a person edits it */}
                      {minutes.edited ? (
                        <ProvenanceTag source="confirmed" label="사람이 편집함" />
                      ) : (
                        <ProvenanceTag source="ai" label={`AI 생성 · ${minutes.llm_model}`} />
                      )}
                    </span>
                  )
                }
                action={
                  !editing && (
                    <UIButton onClick={() => setEditing(true)}>
                      <Pencil />
                      편집
                    </UIButton>
                  )
                }
              >
                {editing ? <MinutesEditor initial={minutes} onSave={save} onCancel={() => setEditing(false)} /> : <MinutesView meeting={meeting} minutes={minutes} onJump={jump} />}
              </Card>
            </div>
          ) : (
            <Card>
              <EmptyState icon="cpu" title="회의록이 아직 생성되지 않았습니다." description={isProcessing(meeting.status) ? "AI 처리가 끝나면 자동으로 표시됩니다." : "처리에 실패했습니다. 위에서 다시 처리할 수 있습니다."} />
            </Card>
          ))}

        {tab === "project" && meeting.project && (
          <div className="space-y-6">
            <ProjectMemoryPanel key={`${meeting.id}-${minutes?.updated_at ?? ""}`} meetingId={meeting.id} projectName={meeting.project.name} />
            <MeetingFindingsCard key={`f-${minutes?.updated_at ?? ""}`} meetingId={meeting.id} projectId={meeting.project.id} />
            {transcript && <MeetingCandidatesCard meetingId={meeting.id} projectId={meeting.project.id} />}
            <MeetingBriefingCard meetingId={meeting.id} projectId={meeting.project.id} agenda={meeting.agenda} attendees={meeting.attendees} />
            <HistoricalContextCard ctx={minutes?.historical_context} />
          </div>
        )}
        {tab === "transcript" && (
          <div className="space-y-6">
            {transcript && transcript.segments.some((s) => s.speaker) && (
              <SpeakerPanel key={JSON.stringify(meeting.speaker_names)} meeting={meeting} transcript={transcript} onSaved={reload} />
            )}
            <Card>
              <TranscriptView transcript={transcript} focusTs={focusTs} speakerNames={meeting.speaker_names} />
            </Card>
          </div>
        )}

        {tab === "documents" &&
          (minutes ? (
            <EmailPanel meeting={meeting} minutes={minutes} documents={documents} history={emails} onChanged={reload} />
          ) : (
            <Card>
              <EmptyState icon="file" title="회의록이 생성된 뒤 문서와 이메일을 만들 수 있습니다." />
            </Card>
          ))}

        {tab === "info" && (
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="회의 정보">
              <dl className="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
                <dt className="muted">목적</dt>
                <dd>{meeting.purpose || "-"}</dd>
                <dt className="muted">안건</dt>
                <dd>
                  <ol className="list-decimal pl-4">
                    {meeting.agenda.map((a, i) => (
                      <li key={i}>{a}</li>
                    ))}
                  </ol>
                </dd>
                <dt className="muted">AI 지시사항</dt>
                <dd className="whitespace-pre-wrap">{meeting.instructions || "-"}</dd>
                <dt className="muted">등록</dt>
                <dd>{formatDateTime(meeting.created_at)}</dd>
              </dl>
            </Card>
            <Card title="음성 파일">
              {meeting.audio ? (
                <dl className="grid grid-cols-[6rem_1fr] gap-y-2 text-sm">
                  <dt className="muted">파일명</dt>
                  <dd className="break-all">{meeting.audio.filename}</dd>
                  <dt className="muted">크기</dt>
                  <dd>{formatBytes(meeting.audio.size_bytes)}</dd>
                  <dt className="muted">길이</dt>
                  <dd>{formatDuration(meeting.audio.duration_seconds)}</dd>
                  <dt className="muted">형식</dt>
                  <dd>{meeting.audio.mime_type}</dd>
                </dl>
              ) : (
                <p className="muted text-sm">없음</p>
              )}
              <p className="muted mt-4 text-xs">원본 음성 파일은 삭제하기 전까지 보존됩니다.</p>
            </Card>
          </div>
        )}
      </div>

      <ReanalyzeDialog
        open={reanalyze}
        meetingId={meeting.id}
        currentModel={minutes?.llm_model ?? null}
        edited={!!minutes?.edited}
        hasTranscript={!!transcript}
        projectName={meeting.project?.name ?? null}
        previousOptions={minutes?.historical_context?.options ?? null}
        onClose={() => setReanalyze(false)}
        onQueued={() => {
          setActionError(null);
          reload();
        }}
      />

      <ConfirmDialog
        open={confirmDelete}
        title="회의를 삭제할까요?"
        confirmLabel="영구 삭제"
        tone="danger"
        loading={deleting}
        onConfirm={remove}
        onCancel={() => setConfirmDelete(false)}
      >
        &lsquo;{meeting.title}&rsquo;의 회의 정보, 전사문, 회의록, 문서, 발송 이력이 모두 삭제됩니다. 이 작업은 되돌릴 수 없습니다.
      </ConfirmDialog>
    </>
  );
}

export default function MeetingDetailPage() {
  return (
    <Suspense fallback={<Loading />}>
      <MeetingDetail />
    </Suspense>
  );
}
