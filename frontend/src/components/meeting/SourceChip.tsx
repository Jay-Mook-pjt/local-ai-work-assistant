"use client";

import Link from "next/link";
import { formatDate } from "@/lib/format";
import type { ContinuitySource } from "@/types/meeting";

/** Earlier meeting a record came from: date + link to its minutes (or "삭제된 회의"). */
export function SourceChip({ s }: { s: Pick<ContinuitySource, "meeting_id" | "meeting_title" | "meeting_date" | "source_exists" | "ref"> }) {
  if (s.source_exists === false)
    return <span className="muted text-xs">출처: {formatDate(s.meeting_date)} {s.meeting_title} (삭제된 회의)</span>;
  return (
    <Link
      href={`/meetings/${s.meeting_id}`}
      className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-700 hover:bg-indigo-50 hover:text-indigo-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-indigo-500/15"
      title="이전 회의록 열기"
    >
      {s.ref && <span className="font-mono">{s.ref}</span>}
      {formatDate(s.meeting_date)} · {s.meeting_title}
    </Link>
  );
}
