"use client";

import { useState, type FormEvent } from "react";
import { Alert, Button, Field } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { formatDate } from "@/lib/format";
import { defaultPreset, presetPeriod } from "@/lib/report";
import { listProjectMeetings } from "@/services/projects";
import { createReport, listTemplates, reportKinds } from "@/services/reports";
import { listAssignees } from "@/services/tasks";
import type { Report, ReportKind } from "@/types/report";

type Props = { projectId?: string; onClose: () => void; onCreated: (r: Report) => void };

/** Mounted only while open, so every opening starts fresh. */
export function NewReportDialog({ open, ...props }: Props & { open: boolean }) {
  return open ? <NewReportForm {...props} /> : null;
}

function NewReportForm({ projectId: fixed, onClose, onCreated }: Props) {
  const { data: kinds } = useAsync(() => reportKinds(), []);
  const [kind, setKind] = useState<ReportKind>("WEEKLY");
  const [project, setProject] = useState(fixed ?? "");
  const [meeting, setMeeting] = useState("");
  const [topic, setTopic] = useState("");
  const [assignee, setAssignee] = useState("");
  const [[from, to], setPeriod] = useState<[string, string]>(() => presetPeriod("this_week"));
  const [title, setTitle] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const info = kinds?.find((k) => k.kind === kind);
  const { data: meetings } = useAsync(() => (info?.scope === "MEETING" && project ? listProjectMeetings(project) : Promise.resolve([])), [info?.scope, project]);
  const { data: people } = useAsync(() => listAssignees(project || undefined), [project]);
  const { data: tpls } = useAsync(() => listTemplates({ kind, project_id: project || undefined }), [kind, project]);
  const chosen = tpls?.find((t) => t.id === templateId);
  const custom = (tpls ?? []).filter((t) => !t.builtin);

  const pickKind = (k: ReportKind) => {
    setKind(k);
    setTemplateId("");
    const p = defaultPreset(k);
    setPeriod(p ? presetPeriod(p) : ["", ""]);
  };
  const missing =
    (info?.scope === "SINGLE" && !project) || (info?.scope === "MEETING" && !meeting) || (info?.needs_topic && !topic.trim()) || (from && to && from > to);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (missing || !info) return;
    setBusy(true);
    setError(null);
    try {
      onCreated(
        await createReport({
          kind,
          project_id: info.scope === "MEETING" ? null : project || null,
          meeting_id: info.scope === "MEETING" ? meeting : null,
          topic: info.needs_topic ? topic.trim() : null,
          assignee: assignee || null,
          period_start: info.scope === "MEETING" ? null : from || null,
          period_end: info.scope === "MEETING" ? null : to || null,
          title: title.trim() || null,
          template_id: templateId || null,
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="새 보고서"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            취소
          </Button>
          <Button type="submit" form="new-report" disabled={!!missing || !info} loading={busy}>
            초안 만들기
          </Button>
        </>
      }
    >
      <form id="new-report" onSubmit={submit} className="space-y-4">
        <Field label="보고서 종류" required htmlFor="r-kind" hint={info ? `구성: ${(chosen ? chosen.sections.map((s) => s.title) : info.sections).join(" · ")}` : undefined}>
          <select id="r-kind" className="field" value={kind} onChange={(e) => pickKind(e.target.value as ReportKind)}>
            <optgroup label="업무 보고">
              {kinds?.filter((k) => !k.si).map((k) => (
                <option key={k.kind} value={k.kind}>
                  {k.label}
                </option>
              ))}
            </optgroup>
            <optgroup label="SI 프로젝트 보고 (프로젝트 1개)">
              {kinds?.filter((k) => k.si).map((k) => (
                <option key={k.kind} value={k.kind}>
                  {k.label}
                </option>
              ))}
            </optgroup>
          </select>
        </Field>
        {custom.length > 0 && (
          <Field label="템플릿" htmlFor="r-template" hint={chosen?.docx_filename ? `DOCX 양식 ‘${chosen.docx_filename}’으로 내보냅니다.` : "고르지 않으면 기본 구성을 씁니다."}>
            <select id="r-template" className="field" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
              <option value="">기본 구성</option>
              {custom.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                  {t.project_id ? " (프로젝트)" : " (공통)"}
                </option>
              ))}
            </select>
          </Field>
        )}
        {!fixed && (
          <Field
            label="프로젝트"
            required={info?.scope !== "MULTI"}
            htmlFor="r-project"
            hint={info?.scope === "MULTI" ? "비워 두면 보관되지 않은 모든 프로젝트를 프로젝트별로 나누어 씁니다." : undefined}
          >
            <ProjectSelect id="r-project" value={project} onChange={(v) => (setProject(v), setMeeting(""), setTemplateId(""))} emptyLabel={info?.scope === "MULTI" ? "전체 프로젝트" : "프로젝트 선택"} />
          </Field>
        )}
        {info?.scope === "MEETING" && (
          <Field label="회의" required htmlFor="r-meeting" hint={project ? undefined : "프로젝트를 먼저 고르세요."}>
            <select id="r-meeting" className="field" value={meeting} onChange={(e) => setMeeting(e.target.value)} disabled={!project}>
              <option value="">회의 선택</option>
              {meetings?.map((m) => (
                <option key={m.id} value={m.id}>
                  {formatDate(m.meeting_date)} · {m.title}
                </option>
              ))}
            </select>
          </Field>
        )}
        {info?.needs_topic && (
          <Field label="검토 주제" required htmlFor="r-topic" hint="회의·문서에 쓰인 단어로 적어야 관련 기록을 찾습니다. 예: 반올림 규칙">
            <input id="r-topic" className="field" maxLength={300} value={topic} onChange={(e) => setTopic(e.target.value)} />
          </Field>
        )}
        {info?.scope !== "MEETING" && (
          <Field
            label="기간"
            htmlFor="r-from"
            hint={info?.si ? (kind === "CHANGE" ? "비워 두면 전체 기간, 고르면 그 기간에 요청된 변경 요청만 씁니다." : "현황 보고서는 작성일 기준 현황으로 씁니다(기간은 제목에만 쓰임).") : "비워 두면 전체 기간입니다."}
            error={from && to && from > to ? "시작일이 종료일보다 늦습니다." : undefined}>
            <div className="flex flex-wrap items-center gap-2">
              <input id="r-from" type="date" className="field w-auto" value={from} onChange={(e) => setPeriod([e.target.value, to])} aria-label="시작일" />
              <span className="muted">~</span>
              <input type="date" className="field w-auto" value={to} onChange={(e) => setPeriod([from, e.target.value])} aria-label="종료일" />
              {(["this_week", "last_week", "this_month", "last_month"] as const).map((p) => (
                <button key={p} type="button" className="rounded border border-slate-300 px-2 py-1 text-xs hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800" onClick={() => setPeriod(presetPeriod(p))}>
                  {{ this_week: "이번 주", last_week: "지난주", this_month: "이번 달", last_month: "지난달" }[p]}
                </button>
              ))}
            </div>
          </Field>
        )}
        {info?.scope !== "MEETING" && !info?.si && (
          <Field label="담당자 (선택)" htmlFor="r-assignee" hint="고르면 업무 표와 업무 기록을 그 담당자 것으로 좁힙니다.">
            <select id="r-assignee" className="field" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
              <option value="">전체</option>
              {people?.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="제목 (선택)" htmlFor="r-title" hint="비워 두면 종류·대상·기간으로 만듭니다.">
          <input id="r-title" className="field" maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <p className="muted text-xs">
          초안은 이 Mac의 로컬 AI가 회의록·업무·결정·이슈·문서 기록(SI 보고서는 요구사항·변경 요청·산출물·WBS·테스트·결함 기록)만으로 작성합니다. 표와 수치는 기록에서 그대로 만듭니다. 회의 분석이 진행 중이면 그 뒤에 작성됩니다. 내보내기 형식(DOCX·PDF)은 보고서 화면에서 고릅니다.
        </p>
        {error && <Alert title="보고서를 만들지 못했습니다.">{error}</Alert>}
      </form>
    </Modal>
  );
}
