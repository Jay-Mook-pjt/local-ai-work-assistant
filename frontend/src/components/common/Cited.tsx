"use client";

import Link from "next/link";
import { useState } from "react";
import { Badge, cx } from "@/components/common/ui";
import { KIND_LABEL, orderSources, parseLine, sourceHref } from "@/lib/chat";
import type { ChatSource } from "@/types/chat";

/** Shared by the assistant and reports: text with [S#] citation chips and the "근거 없음" marker. Never HTML. */
export function CitedText({ text, onRef }: { text: string; onRef: (ref: string) => void }) {
  return (
    <div className="space-y-1 text-sm leading-relaxed break-words">
      {text.split("\n").map((line, i) =>
        line.trim() ? (
          <p key={i}>
            {parseLine(line).map((s, j) =>
              s.kind === "ref" ? (
                <button
                  key={j}
                  type="button"
                  onClick={() => onRef(s.ref)}
                  className="mx-0.5 rounded bg-indigo-50 px-1 font-mono text-[11px] text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-500/15 dark:text-indigo-300"
                  title="근거 기록 보기"
                >
                  {s.ref}
                </button>
              ) : s.kind === "bold" ? (
                <strong key={j}>{s.text}</strong>
              ) : s.kind === "unbacked" ? (
                <span key={j} className="ml-1 rounded bg-amber-100 px-1 text-[11px] text-amber-800 dark:bg-amber-500/15 dark:text-amber-300">
                  근거 없음
                </span>
              ) : (
                <span key={j}>{s.text}</span>
              ),
            )}
          </p>
        ) : null,
      )}
    </div>
  );
}

export function SourceList({ sources, content, focus }: { sources: ChatSource[]; content: string; focus: string | null }) {
  const [open, setOpen] = useState(false);
  const shown = open || focus ? orderSources(sources, content) : orderSources(sources, content).filter((s) => s.cited);
  return (
    <div className="mt-3 border-t border-slate-200 pt-2 dark:border-slate-800">
      <button type="button" onClick={() => setOpen((v) => !v)} className="muted flex items-center gap-1 text-xs hover:text-slate-900 dark:hover:text-slate-100">
        참고한 기록 {sources.length}건 (인용 {sources.filter((s) => s.cited).length}건) · {open ? "인용한 기록만" : "모두 보기"}
      </button>
      {shown.length > 0 && (
        <ul className="mt-2 space-y-1.5">
          {shown.map((s) => {
            const href = sourceHref(s.link);
            return (
              <li
                key={s.ref}
                id={`src-${s.ref}`}
                className={cx(
                  "rounded-lg border px-3 py-2 text-xs",
                  focus === s.ref ? "border-indigo-400 bg-indigo-50/60 dark:border-indigo-500/60 dark:bg-indigo-500/10" : "border-slate-200 dark:border-slate-800",
                )}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-indigo-700 dark:text-indigo-300">{s.ref}</span>
                  <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{KIND_LABEL[s.kind] ?? s.kind}</Badge>
                  <span className="muted">{s.project_name}</span>
                  {s.date && <span className="muted tabular-nums">{s.date}</span>}
                  {!s.cited && <span className="muted">(답변에 인용 안 됨)</span>}
                </div>
                <p className="mt-1 font-medium">
                  {href ? (
                    <Link href={href} className="hover:text-indigo-600 dark:hover:text-indigo-400">
                      {s.title}
                    </Link>
                  ) : (
                    s.title
                  )}
                </p>
                <p className="muted mt-0.5 break-words">{s.text}</p>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

