"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Alert, Badge, Button, Card, Field, cx } from "@/components/common/ui";
import { ChipInput } from "@/components/meeting/ListInput";
import { Modal } from "@/components/project/ProjectDialogs";
import { useAsync } from "@/hooks/useAsync";
import { STATUS_LABEL } from "@/lib/briefing";
import { formatDateTime, todayIso } from "@/lib/format";
import { createBriefing, meetingBriefing } from "@/services/briefings";
import { listProjectDocuments } from "@/services/knowledge";
import type { Briefing, BriefingCreate, BriefingDetail } from "@/types/briefing";

export function BriefingStatusBadge({ b }: { b: Pick<Briefing, "status" | "stale"> }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      <Badge
        className={cx(
          b.status === "READY" && "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300",
          b.status === "PENDING" && "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300",
          b.status === "FAILED" && "bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300",
        )}
      >
        {STATUS_LABEL[b.status] ?? b.status}
      </Badge>
      {b.stale && <Badge className="bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">기록 변경됨</Badge>}
    </span>
  );
}

type Props = { projectId: string; onClose: () => void; onCreated: (b: BriefingDetail) => void };

/** Mounted only while open, so every opening starts fresh. */
export function NewBriefingDialog({ open, ...props }: Props & { open: boolean }) {
  return open ? <NewBriefingForm {...props} /> : null;
}

function NewBriefingForm({ projectId, onClose, onCreated }: Props) {
  const [date, setDate] = useState(todayIso);
  const [agenda, setAgenda] = useState<string[]>([]);
  const [attendees, setAttendees] = useState<string[]>([]);
  const [docs, setDocs] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { data: documents } = useAsync(() => listProjectDocuments(projectId), [projectId]);
  const usable = (documents ?? []).filter((d) => d.text_status === "EXTRACTED");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onCreated(await createBriefing(projectId, { scheduled_date: date || null, agenda, attendees, document_ids: docs }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      title="회의 사전 브리핑"
      wide
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            취소
          </Button>
          <Button type="submit" form="new-briefing" loading={busy}>
            브리핑 만들기
          </Button>
        </>
      }
    >
      <form id="new-briefing" onSubmit={submit} className="space-y-4">
        <p className="muted text-xs">회의 예정일 이전의 이 프로젝트 기록만 사용합니다. 기록 항목은 바로 표시되고, 확인 질문·추천 안건은 로컬 AI가 근거 번호를 붙여 이어서 작성합니다.</p>
        <Field label="회의 예정일" htmlFor="b-date" hint="이 날짜를 기준으로 기한 지남 여부를 판단합니다.">
          <input id="b-date" type="date" className="field w-auto" value={date} onChange={(e) => setDate(e.target.value)} />
        </Field>
        <Field label="안건" htmlFor="b-agenda" hint="쉼표 또는 Enter로 구분 · 안건과 관련된 기록이 먼저 표시됩니다.">
          <ChipInput id="b-agenda" value={agenda} onChange={setAgenda} placeholder="예: CheckMATE 재검증 결과" />
        </Field>
        <Field label="참석자" htmlFor="b-att" hint="선택 사항">
          <ChipInput id="b-att" value={attendees} onChange={setAttendees} placeholder="이름" />
        </Field>
        <Field label="함께 볼 문서" hint={usable.length ? "선택 사항 · 텍스트가 추출된 문서만 표시됩니다." : "텍스트가 추출된 문서가 없습니다."}>
          {usable.length > 0 && (
            <ul className="max-h-40 space-y-1 overflow-y-auto">
              {usable.map((d) => (
                <li key={d.id}>
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={docs.includes(d.id)}
                      onChange={(e) => setDocs((v) => (e.target.checked ? [...v, d.id] : v.filter((x) => x !== d.id)))}
                    />
                    <span className="truncate">{d.title}</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </Field>
        {error && <Alert title="브리핑을 만들지 못했습니다.">{error}</Alert>}
      </form>
    </Modal>
  );
}

/** One-click briefing from inputs already on screen (new-meeting form, meeting page). Opens in a new tab so the form is kept. */
export function QuickBriefingButton({
  projectId,
  body,
  label = "사전 브리핑 만들기",
  newTab = true,
  onCreated,
}: {
  projectId: string;
  body: BriefingCreate;
  label?: string;
  newTab?: boolean;
  onCreated?: (b: BriefingDetail) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<BriefingDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      const b = await createBriefing(projectId, body);
      setMade(b);
      onCreated?.(b);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2">
      <Button type="button" variant="secondary" icon="report" loading={busy} onClick={go}>
        {label}
      </Button>
      {made && (
        <p className="text-xs">
          <Link href={`/briefings/${made.id}`} target={newTab ? "_blank" : undefined} className="text-indigo-600 hover:underline dark:text-indigo-400">
            브리핑 열기{newTab ? " ↗" : ""}
          </Link>
          <span className="muted"> · {made.reused ? "같은 조건의 기존 브리핑" : "새로 만듦"} · {formatDateTime(made.created_at)}</span>
        </p>
      )}
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
    </div>
  );
}

/** Meeting page, project tab: the latest briefing for this meeting, or a button to make one (records before the meeting date only). */
export function MeetingBriefingCard({ meetingId, projectId, agenda, attendees }: { meetingId: string; projectId: string; agenda: string[]; attendees: string[] }) {
  const { data, loading, setData } = useAsync(() => meetingBriefing(meetingId), [meetingId], { pollMs: 2500, shouldPoll: (d) => d?.status === "PENDING" });
  return (
    <Card title="회의 사전 브리핑">
      {loading && data === undefined ? (
        <p className="muted text-sm">불러오는 중…</p>
      ) : data ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <Link href={`/briefings/${data.id}`} className="font-medium hover:text-indigo-600 dark:hover:text-indigo-400">
              {data.scheduled_date} 회의 브리핑 보기
            </Link>
            <p className="muted text-xs">{formatDateTime(data.created_at)} 작성 · 이 회의 날짜 이전의 기록만 사용</p>
          </div>
          <BriefingStatusBadge b={data} />
        </div>
      ) : (
        <div className="space-y-2">
          <p className="muted text-sm">이 회의 날짜 이전의 프로젝트 기록으로 확인할 사항·미완료 업무·지난 결정을 모아 봅니다.</p>
          <QuickBriefingButton projectId={projectId} body={{ meeting_id: meetingId, agenda, attendees }} newTab={false} onCreated={setData} />
        </div>
      )}
    </Card>
  );
}
