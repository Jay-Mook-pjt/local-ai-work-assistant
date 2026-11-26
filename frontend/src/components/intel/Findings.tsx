"use client";

import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Button, Card, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { REVIEW_LABEL, TARGET_LABEL, TYPE_LABEL, TYPE_ORDER, TYPE_TONE, byAttention } from "@/lib/finding";
import { listFindings, meetingFindings, rescanFindings } from "@/services/findings";
import type { Finding, FindingAspect, FindingType } from "@/types/finding";

const ASPECTS: { id: FindingAspect; label: string }[] = [
  { id: "STATUS", label: "상태" },
  { id: "CONTENT", label: "내용" },
  { id: "ASSIGNEE", label: "담당자" },
  { id: "SCHEDULE", label: "일정" },
  { id: "MENTION", label: "반복 언급" },
  { id: "REQUIREMENT", label: "요구사항" },
];

function meetingHref(id: string, ts: string | null) {
  return `/meetings/${encodeURIComponent(id)}${ts && /^\d{2}:\d{2}:\d{2}$/.test(ts) ? `?ts=${ts}` : ""}`;
}

export function FindingRow({ f, showMeeting = true }: { f: Finding; showMeeting?: boolean }) {
  const review = REVIEW_LABEL[f.review_status];
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        <Badge className={TYPE_TONE[f.finding_type]}>{f.type_label || TYPE_LABEL[f.finding_type]}</Badge>
        <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {TARGET_LABEL[f.target_type]} · {f.aspect_label}
        </Badge>
        {review && <Badge className="bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300">{review}</Badge>}
        <span className="muted">{f.origin_label}</span>
        {showMeeting && f.meeting_date && (
          <Link href={meetingHref(f.meeting_id, f.timestamp)} className="muted hover:text-indigo-600">
            {f.meeting_date} {f.meeting_title}
            {f.timestamp && ` · ${f.timestamp}`}
          </Link>
        )}
      </div>
      <p className="mt-1 text-sm font-medium break-words">{f.subject}</p>
      {(f.before || f.after) && (
        <p className="mt-0.5 text-sm break-words">
          {f.before && f.before !== f.subject && <span className="muted">{f.before}</span>}
          {f.before && f.after && <span className="muted">{f.before !== f.subject ? " → " : "→ "}</span>}
          {f.after && <span>{f.after}</span>}
        </p>
      )}
      {f.evidence && <p className="muted mt-1 text-xs break-words">근거: “{f.evidence}”</p>}
      {f.note && <p className="mt-1 text-xs break-words text-slate-600 dark:text-slate-400">{f.note}</p>}
      {f.ref_meeting_id && f.ref_meeting_id !== f.meeting_id && (
        <p className="muted mt-1 text-xs">
          비교한 이전 기록:{" "}
          <Link href={meetingHref(f.ref_meeting_id, null)} className="hover:text-indigo-600">
            {f.ref_meeting_date} {f.ref_meeting_title}
          </Link>
        </p>
      )}
    </li>
  );
}

/** Project page tab: every continuity judgement of the project, searchable. */
export function ProjectFindings({ projectId }: { projectId: string }) {
  const [type, setType] = useState<FindingType | undefined>();
  const [aspect, setAspect] = useState<FindingAspect | undefined>();
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const { data, error, reload } = useAsync(() => listFindings(projectId, { type, aspect, q }), [projectId, type, aspect, q]);

  const rescan = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const c = await rescanFindings(projectId);
      const n = Object.values(c).reduce((a, b) => a + (b ?? 0), 0);
      setMsg({ tone: "success", text: `규칙 점검을 다시 실행했습니다. 규칙으로 찾은 항목 ${n}건 (업무·결정·이슈는 바뀌지 않았습니다).` });
      reload();
    } catch (e) {
      setMsg({ tone: "error", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  const total = data ? Object.values(data.counts).reduce((a, b) => a + (b ?? 0), 0) : 0;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">연속성 분석</h2>
          <p className="muted mt-0.5 text-xs">
            회의마다 이전 회의 기록과 비교한 결과입니다. 담당자·일정 변경, 반복 미완료, 반복 이슈, 결정 충돌은 규칙으로 찾고, 업무·결정 자체는 바꾸지 않습니다.
          </p>
        </div>
        <Button variant="secondary" icon="refresh" loading={busy} onClick={rescan}>
          규칙 점검 다시 실행
        </Button>
      </div>
      {msg && <Alert tone={msg.tone}>{msg.text}</Alert>}

      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => setType(undefined)}
          className={cx("rounded-full border px-2.5 py-1 text-xs", !type ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" : "border-slate-300 dark:border-slate-700")}
        >
          전체 {total}
        </button>
        {TYPE_ORDER.map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setType(type === t ? undefined : t)}
            className={cx(
              "rounded-full border px-2.5 py-1 text-xs",
              type === t ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300" : "border-slate-300 dark:border-slate-700",
            )}
          >
            {TYPE_LABEL[t]} {data?.counts[t] ?? 0}
          </button>
        ))}
      </div>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setQ(draft.trim());
        }}
      >
        <select aria-label="항목" className="field w-auto" value={aspect ?? ""} onChange={(e) => setAspect((e.target.value || undefined) as FindingAspect | undefined)}>
          <option value="">모든 항목</option>
          {ASPECTS.map((a) => (
            <option key={a.id} value={a.id}>
              {a.label}
            </option>
          ))}
        </select>
        <input className="field min-w-0 flex-1" maxLength={100} placeholder="내용·근거 검색" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="검색어" />
        <Button type="submit" variant="secondary" icon="search">
          검색
        </Button>
      </form>

      {error && <Alert title="연속성 분석을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && data.items.length === 0 && (
        <p className="muted text-sm">{total === 0 && !q && !aspect ? "아직 분석 결과가 없습니다. 회의가 2회 이상 쌓이면 이전 회의와 비교한 결과가 표시됩니다." : "조건에 맞는 결과가 없습니다."}</p>
      )}
      {data && data.items.length > 0 && (
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {data.items.map((f) => (
            <FindingRow key={f.id} f={f} />
          ))}
        </ul>
      )}
    </div>
  );
}

/** Meeting page, project tab: this meeting's judgements, what needs attention first. */
export function MeetingFindingsCard({ meetingId, projectId }: { meetingId: string; projectId: string }) {
  const { data, error } = useAsync(() => meetingFindings(meetingId), [meetingId]);
  const items = data ? byAttention(data) : [];
  const attention = items.filter((f) => ["CONFLICT", "NEEDS_CONFIRMATION", "CHANGED", "DELAYED"].includes(f.finding_type));
  const [all, setAll] = useState(false);
  const shown = all ? items : attention;
  return (
    <Card
      title={`이전 회의와 비교 (${data?.length ?? 0})`}
      action={
        <Link href={`/projects/${projectId}?tab=continuity`} className="text-xs text-indigo-600 hover:underline dark:text-indigo-400">
          프로젝트 전체 보기
        </Link>
      }
    >
      {error && <Alert title="비교 결과를 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && data.length === 0 && <p className="muted text-sm">이전 회의와 비교한 결과가 없습니다.</p>}
      {data && data.length > 0 && (
        <>
          {shown.length === 0 ? (
            <p className="muted text-sm">충돌·확인 필요·변경·지연 항목이 없습니다.</p>
          ) : (
            <ul className="divide-y divide-slate-200 dark:divide-slate-800">
              {shown.map((f) => (
                <FindingRow key={f.id} f={f} showMeeting={false} />
              ))}
            </ul>
          )}
          {items.length > attention.length && (
            <button type="button" onClick={() => setAll((v) => !v)} className="muted mt-2 text-xs hover:text-indigo-600">
              {all ? "주의 항목만 보기" : `계속·신규·완료 포함 전체 ${items.length}건 보기`}
            </button>
          )}
        </>
      )}
    </Card>
  );
}
