"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Card, Loading, ProgressBar } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { CATEGORY_LABEL, CR_TYPE_LABEL, PRIORITY_LABEL } from "@/lib/req";
import { formatDateTime } from "@/lib/format";
import { decideCandidate, meetingCandidates, runMeetingCandidates } from "@/services/ai";
import type { Candidate } from "@/types/ai";
import type { CrType, ReqCategory, ReqPriority } from "@/types/req";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const RUNNING = ["PENDING", "RUNNING"];

function CandidateRow({ c, projectId, meetingId, canDecide, busy, onDecide }: { c: Candidate; projectId: string; meetingId: string; canDecide: boolean; busy: boolean; onDecide: (approve: boolean, edits?: Record<string, unknown>) => void }) {
  const [title, setTitle] = useState(c.proposed.title);
  const p = c.proposed as Record<string, string | null>;
  const ts = c.evidence?.timestamp;
  return (
    <li className="space-y-1 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <Badge className={c.kind === "REQ_CANDIDATE" ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300" : "bg-orange-100 text-orange-800 dark:bg-orange-500/15 dark:text-orange-300"}>
          {c.kind_label} 후보
        </Badge>
        {c.status === "PENDING" && canDecide ? (
          <input className="field min-w-48 flex-1 py-1 text-sm" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} aria-label="후보 제목" />
        ) : (
          <b className="min-w-0 flex-1">{c.created?.title ?? c.proposed.title}</b>
        )}
        <span className="muted text-xs">
          {c.kind === "REQ_CANDIDATE"
            ? `${CATEGORY_LABEL[p.category as ReqCategory] ?? p.category} · 우선순위 ${PRIORITY_LABEL[p.priority as ReqPriority] ?? p.priority}`
            : CR_TYPE_LABEL[p.cr_type as CrType] ?? p.cr_type}
        </span>
      </div>
      {(p.description || p.reason) && <p className="text-xs">{p.description || p.reason}</p>}
      {c.kind === "CR_CANDIDATE" && (p.before_text || p.after_text) && (
        <p className="muted text-xs">
          변경 전 {p.before_text || "-"} → 변경 후 {p.after_text || "-"}
        </p>
      )}
      {c.evidence && (
        <p className="muted text-xs">
          근거 발언{" "}
          {ts && (
            <Link href={`/meetings/${meetingId}?tab=transcript#t=${ts}`} className="font-mono hover:text-indigo-600">
              [{ts}]
            </Link>
          )}{" "}
          “{c.evidence.quote}”
        </p>
      )}
      {c.evidence?.similar_to && <p className="text-xs text-amber-700 dark:text-amber-400">이미 있는 {c.evidence.similar_to}와 비슷합니다. 중복인지 확인하세요.</p>}
      <div className="flex flex-wrap items-center gap-2">
        {c.status === "PENDING" ? (
          canDecide ? (
            <>
              <Button className="px-2.5 py-1 text-xs" disabled={busy || !title.trim()} onClick={() => onDecide(true, title.trim() !== c.proposed.title ? { title: title.trim() } : undefined)}>
                초안으로 등록
              </Button>
              <Button variant="secondary" className="px-2.5 py-1 text-xs" disabled={busy} onClick={() => onDecide(false)}>
                등록 안 함
              </Button>
            </>
          ) : (
            <span className="muted text-xs">PM·PL이 등록 여부를 정합니다.</span>
          )
        ) : c.status === "APPROVED" ? (
          <span className="text-xs text-emerald-700 dark:text-emerald-400">
            {c.decided_by} 등록 ·{" "}
            {c.created && (
              <Link href={`/projects/${projectId}?tab=${c.kind === "REQ_CANDIDATE" ? "requirements" : "changes"}`} className="font-mono hover:underline">
                {c.created.code}
              </Link>
            )}
          </span>
        ) : (
          <span className="muted text-xs">
            {c.status === "REJECTED" ? "등록 안 함" : c.status} · {c.decided_by}
          </span>
        )}
      </div>
    </li>
  );
}

/** Meeting → requirement / change-request candidates (SI-H). Nothing is created until a PM/PL registers one. */
export function MeetingCandidatesCard({ meetingId, projectId }: { meetingId: string; projectId: string }) {
  const data = useAsync(() => meetingCandidates(meetingId), [meetingId], { pollMs: 3000, shouldPoll: (d) => !!d?.job && RUNNING.includes(d.job.status) });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      data.reload();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const d = data.data;
  const running = !!d?.job && RUNNING.includes(d.job.status);
  const pending = d?.candidates.filter((c) => c.status === "PENDING") ?? [];
  const done = d?.candidates.filter((c) => c.status !== "PENDING") ?? [];
  return (
    <Card
      title="요구사항 · 변경 요청 후보 (AI)"
      action={
        d?.can.run ? (
          <Button variant="secondary" icon="cpu" className="px-3 py-1.5 text-xs" loading={busy || running} onClick={() => void act(() => runMeetingCandidates(meetingId))}>
            {d.job ? "다시 찾기" : "후보 찾기"}
          </Button>
        ) : undefined
      }
    >
      <p className="muted mb-3 text-xs">
        로컬 AI가 전사 기록에서 요구사항·변경 요청이 될 만한 발언을 찾습니다. 근거 발언이 기록에 실제로 있는 후보만 남기고, PM·PL이 ‘초안으로 등록’해야 요구사항·변경 요청이 만들어집니다.
      </p>
      {(error || data.error) && <Alert>{error ?? data.error?.message}</Alert>}
      {!d && !data.error && <Loading />}
      {d?.job && running && (
        <div className="mb-3 space-y-1">
          <p className="text-xs">{d.job.message ?? "대기 중"}</p>
          <ProgressBar value={d.job.progress} />
        </div>
      )}
      {d?.job?.status === "FAILED" && <Alert>{d.job.error ?? d.job.message ?? "후보를 찾지 못했습니다."}</Alert>}
      {d?.job?.status === "COMPLETED" && d.job.result && (
        <p className="muted mb-2 text-xs">
          {formatDateTime(d.job.created_at)} · 요구사항 후보 {String(d.job.result.requirements ?? 0)}건, 변경 요청 후보 {String(d.job.result.change_requests ?? 0)}건
          {Array.isArray(d.job.result.dropped) && d.job.result.dropped.length > 0 && ` · 근거가 맞지 않아 뺀 답 ${d.job.result.dropped.length}건`}
          {d.job.result.truncated ? " · 회의가 길어 앞부분만 읽었습니다" : ""}
        </p>
      )}
      {d && !d.job && d.candidates.length === 0 && <p className="muted text-sm">아직 후보를 찾지 않았습니다.</p>}
      {d && d.job?.status === "COMPLETED" && d.candidates.length === 0 && <p className="muted text-sm">이 회의에서는 후보가 없습니다.</p>}
      <ul className="space-y-2">
        {[...pending, ...done].map((c) => (
          <CandidateRow
            key={c.id}
            c={c}
            projectId={projectId}
            meetingId={meetingId}
            busy={busy}
            canDecide={c.kind === "REQ_CANDIDATE" ? !!d?.can.decide_requirement : !!d?.can.decide_change}
            onDecide={(approve, edits) => void act(() => decideCandidate(c.id, approve, edits))}
          />
        ))}
      </ul>
    </Card>
  );
}
