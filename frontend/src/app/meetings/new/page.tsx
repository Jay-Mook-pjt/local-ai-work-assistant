"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { Alert, Button, Card, Field, LinkButton, Loading, PageHeader, ProgressBar } from "@/components/common/ui";
import { AudioDropzone } from "@/components/meeting/AudioDropzone";
import { ChipInput, RowListInput } from "@/components/meeting/ListInput";
import { QuickBriefingButton } from "@/components/briefing/BriefingDialogs";
import { ProjectContextSummary, ProjectSelect } from "@/components/project/ProjectPicker";
import { readAudioDuration } from "@/lib/audioValidation";
import { todayIso } from "@/lib/format";
import { createMeeting, type CreateStep } from "@/services/meetings";
import type { AnalyzeOptions } from "@/types/meeting";

const INSTRUCTION_PRESETS = [
  "담당자별 업무와 후속 조치를 중심으로 정리해 줘.",
  "결정사항과 단순 논의사항을 구분해 줘.",
  "다음 회의에서 확인해야 할 내용을 별도로 작성해 줘.",
  "기술적인 이슈와 리스크를 따로 정리해 줘.",
];

type Errors = Partial<Record<"title" | "meeting_date" | "agenda" | "audio", string>>;

function NewMeetingForm() {
  const router = useRouter();
  const search = useSearchParams();
  const presetProject = search.get("project");
  const [projectId, setProjectId] = useState(presetProject && /^[0-9a-f]{32}$/.test(presetProject) ? presetProject : "");
  const [memoryOptions, setMemoryOptions] = useState<AnalyzeOptions>({});
  const [title, setTitle] = useState("");
  const [date, setDate] = useState(todayIso);
  const [attendees, setAttendees] = useState<string[]>([]);
  const [purpose, setPurpose] = useState("");
  const [agenda, setAgenda] = useState<string[]>([""]);
  const [instructions, setInstructions] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [duration, setDuration] = useState<number | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [step, setStep] = useState<{ step: CreateStep; ratio?: number } | null>(null);

  const onFile = (f: File, err: string | null) => {
    setFile(f);
    setFileError(err);
    setDuration(null);
    if (!err) void readAudioDuration(f).then(setDuration);
  };

  const addPreset = (p: string) => setInstructions((v) => (v.includes(p) ? v : v ? `${v.trimEnd()} ${p}` : p));

  const validate = (): Errors => {
    const e: Errors = {};
    if (!title.trim()) e.title = "회의 제목을 입력하세요.";
    else if (title.trim().length > 200) e.title = "제목은 200자 이내로 입력하세요.";
    if (!date) e.meeting_date = "회의 날짜를 선택하세요.";
    if (!agenda.some((a) => a.trim())) e.agenda = "안건을 1개 이상 입력하세요.";
    if (!file) e.audio = "음성 파일을 선택하세요.";
    else if (fileError) e.audio = fileError;
    return e;
  };

  // After the first submit attempt, errors update live as the user fixes them.
  const errors: Errors = submitted ? validate() : {};

  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    setSubmitted(true);
    const e = validate();
    if (Object.keys(e).length || !file) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const { meeting } = await createMeeting(
        {
          title: title.trim(),
          meeting_date: date,
          attendees,
          purpose: purpose.trim(),
          agenda: agenda.map((a) => a.trim()).filter(Boolean),
          instructions: instructions.trim(),
          project_id: projectId || null,
        },
        file,
        (st, ratio) => setStep({ step: st, ratio }),
        projectId ? memoryOptions : {},
      );
      router.push(`/meetings/${meeting.id}`);
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : String(err));
      setSubmitting(false);
      setStep(null);
    }
  };

  return (
    <>
      <PageHeader title="새 회의록 생성" description="회의 정보와 음성 파일을 입력하면 로컬 AI가 회의록 초안을 만듭니다." />
      <form onSubmit={submit} noValidate className="grid gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Card title="회의 기본정보">
            <div className="grid gap-5 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <Field label="회의 제목" required htmlFor="title" error={errors.title}>
                  <input id="title" className="field" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="예: DB생명 방카슈랑스 테스트 자동화 회의" maxLength={200} />
                </Field>
              </div>
              <Field label="회의 날짜" required htmlFor="date" error={errors.meeting_date}>
                <input id="date" type="date" className="field" value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field label="참석자" htmlFor="attendees" hint="Enter 또는 쉼표로 구분">
                <ChipInput id="attendees" value={attendees} onChange={setAttendees} placeholder="예: 김민수 과장" />
              </Field>
              <div className="sm:col-span-2">
                <Field label="회의 목적" htmlFor="purpose">
                  <input id="purpose" className="field" value={purpose} onChange={(e) => setPurpose(e.target.value)} placeholder="예: 테스트 자동화 진행 현황 점검 및 일정 확정" />
                </Field>
              </div>
            </div>
          </Card>

          <Card title="회의 안건">
            <RowListInput value={agenda} onChange={setAgenda} placeholder="예: 상품설명서 검증 진행사항" addLabel="안건 추가" />
            {errors.agenda && <p className="mt-2 text-xs text-red-600 dark:text-red-400">{errors.agenda}</p>}
          </Card>

          <Card title="AI 추가 지시사항">
            <textarea
              className="field min-h-28 resize-y"
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="회의록을 어떻게 정리할지 AI에게 알려주세요."
              maxLength={2000}
              aria-label="AI 추가 지시사항"
            />
            <div className="mt-3 flex flex-wrap gap-2">
              {INSTRUCTION_PRESETS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => addPreset(p)}
                  className="rounded-full border border-slate-300 px-3 py-1 text-xs text-slate-600 hover:border-indigo-400 hover:text-indigo-700 dark:border-slate-700 dark:text-slate-300 dark:hover:text-indigo-300"
                >
                  + {p}
                </button>
              ))}
            </div>
            <p className="muted mt-3 text-xs">AI는 회의에서 언급되지 않은 담당자·날짜·결정사항을 만들지 않으며, 불확실한 내용은 &lsquo;미확인&rsquo;으로 표시합니다.</p>
          </Card>
        </div>

        <div className="space-y-6">
          <Card title="프로젝트">
            <Field label="이 회의가 속한 프로젝트" htmlFor="project" hint="선택 사항 · 나중에 회의 화면에서 연결하거나 바꿀 수 있습니다.">
              <ProjectSelect
                id="project"
                value={projectId}
                onChange={(id) => {
                  setProjectId(id);
                  setMemoryOptions({}); // selections belong to the previous project
                }}
              />
            </Field>
            {projectId && (
              <div className="mt-4 border-t border-slate-200 pt-4 dark:border-slate-800">
                <ProjectContextSummary
                  projectId={projectId}
                  query={{ title, agenda: agenda.filter((a) => a.trim()), purpose, meeting_date: date || null }}
                  options={memoryOptions}
                  onOptionsChange={setMemoryOptions}
                />
                <div className="mt-4 border-t border-slate-200 pt-4 dark:border-slate-800">
                  <p className="muted mb-2 text-xs">회의 전에 확인할 사항·미완료 업무·지난 결정을 모은 브리핑을 새 탭에서 봅니다. (입력 중인 내용은 유지됩니다)</p>
                  <QuickBriefingButton
                    projectId={projectId}
                    body={{ scheduled_date: date || null, agenda: agenda.map((a) => a.trim()).filter(Boolean), attendees }}
                  />
                </div>
              </div>
            )}
          </Card>

          <Card title="음성 파일">
            <AudioDropzone
              file={file}
              duration={duration}
              error={fileError ?? undefined}
              onSelect={onFile}
              onClear={() => {
                setFile(null);
                setFileError(null);
                setDuration(null);
              }}
            />
            {(fileError || errors.audio) && <p className="mt-2 text-xs text-red-600 dark:text-red-400">{fileError ?? errors.audio}</p>}
          </Card>

          <Card title="생성">
            <ol className="muted mb-4 list-decimal space-y-1 pl-5 text-xs">
              <li>음성 파일 업로드 및 변환</li>
              <li>MLX Whisper 음성 인식 (타임스탬프 포함)</li>
              <li>Ollama 구간별 분석 및 통합</li>
              <li>회의록 초안 생성 → 검토·수정</li>
            </ol>
            {step && (
              <div className="mb-4 space-y-1.5">
                <ProgressBar value={step.step === "uploading" ? Math.round((step.ratio ?? 0) * 100) : step.step === "queueing" ? 100 : 0} />
                <p className="muted text-xs">
                  {step.step === "creating" && "회의 등록 중…"}
                  {step.step === "uploading" && (step.ratio ?? 0) < 1 && `음성 파일 업로드 중… ${Math.round((step.ratio ?? 0) * 100)}%`}
                  {step.step === "uploading" && (step.ratio ?? 0) >= 1 && "파일 검증 중…"}
                  {step.step === "queueing" && "AI 처리 대기열에 등록 중…"}
                </p>
              </div>
            )}
            {submitError && (
              <div className="mb-4">
                <Alert title="회의 등록에 실패했습니다.">{submitError}</Alert>
              </div>
            )}
            <div className="flex gap-2">
              <Button type="submit" icon="cpu" loading={submitting} className="flex-1">
                회의록 생성
              </Button>
              <LinkButton href="/meetings" variant="secondary">
                취소
              </LinkButton>
            </div>
          </Card>
        </div>
      </form>
    </>
  );
}

// The form defaults the date to "today", which must be computed per visit,
// not at build time — so it renders behind a Suspense boundary.
export default function NewMeetingPage() {
  return (
    <Suspense fallback={<Loading />}>
      <NewMeetingForm />
    </Suspense>
  );
}
