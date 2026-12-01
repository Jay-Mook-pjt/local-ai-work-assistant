"use client";

import Link from "next/link";
import { Icon } from "@/components/common/Icon";
import { JobStatusBadge } from "@/components/common/ui";
import { formatDate, formatDuration } from "@/lib/format";
import type { Meeting } from "@/types/meeting";

export function MeetingList({ meetings, compact, hideProject }: { meetings: Meeting[]; compact?: boolean; hideProject?: boolean }) {
  return (
    <ul className="divide-y divide-border">
      {meetings.map((m) => (
        <li key={m.id}>
          <Link href={`/meetings/${m.id}`} className="group -mx-2 flex items-center gap-4 rounded-lg px-2 py-3 hover:bg-surface-muted">
            <div className="hidden h-10 w-10 shrink-0 flex-col items-center justify-center rounded-lg bg-surface-muted text-foreground-secondary sm:flex">
              <span className="text-caption leading-none">{Number(m.meeting_date.slice(5, 7))}월</span>
              <span className="text-sm leading-tight font-semibold">{Number(m.meeting_date.slice(8, 10))}</span>
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium group-hover:text-primary">
                {m.project && !hideProject && (
                  <span className="mr-1.5 rounded bg-primary-subtle px-1.5 py-0.5 font-mono text-caption font-normal text-primary" title={m.project.name}>
                    {m.project.project_code}
                  </span>
                )}
                {m.title}
              </p>
              <p className="muted mt-0.5 truncate text-xs">
                {formatDate(m.meeting_date)}
                {m.audio && ` · ${formatDuration(m.audio.duration_seconds)}`}
                {!compact && m.attendees.length > 0 && ` · ${m.attendees.join(", ")}`}
              </p>
            </div>
            <JobStatusBadge status={m.status} />
            <Icon name="chevronRight" className="h-4 w-4 shrink-0 text-muted-foreground" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
