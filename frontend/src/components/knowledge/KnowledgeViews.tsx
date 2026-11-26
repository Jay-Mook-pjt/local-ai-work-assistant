"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Icon } from "@/components/common/Icon";
import {
  Alert,
  Badge,
  Button,
  ConfirmDialog,
  EmptyState,
} from "@/components/common/ui";
import { TextStatusBadge } from "@/components/knowledge/DocumentDialogs";
import { formatBytes, formatDate, formatDateTime } from "@/lib/format";
import { FILE_TYPE_LABEL, highlight, meetingHitHref } from "@/lib/knowledge";
import { useAsync } from "@/hooks/useAsync";
import {
  deleteDocument,
  downloadUrl,
  reindexDocument,
  search,
  semanticIndex,
  semanticStatus,
  setSemantic,
} from "@/services/knowledge";
import {
  FILE_TYPES,
  type FileType,
  type KnowledgeDocument,
  type SearchKind,
  type SearchResponse,
} from "@/types/knowledge";

/** PI-6: whether meaning-based search is on, and how much of this project is ready for it. */
function SemanticLine({
  projectId,
  last,
}: {
  projectId: string;
  last: SearchResponse | null;
}) {
  const { data, setData, reload } = useAsync(
    () => semanticStatus(projectId),
    [projectId, last],
    {
      pollMs: 3000,
      shouldPoll: (d) => !!d?.pending,
    },
  );
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const toggle = async () => {
    setBusy(true);
    try {
      setData({
        ...(await setSemantic(!data.enabled)),
        covered: data.covered,
        total: data.total,
        pending: data.pending,
      });
      reload();
    } finally {
      setBusy(false);
    }
  };
  const missing =
    data.total != null && data.covered != null && data.covered < data.total;
  return (
    <p className="muted flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      <span>
        의미 기반 검색 {data.enabled ? "켜짐" : "꺼짐"} · 로컬 모델 {data.model}
        {data.installed === false && " (설치되지 않음)"}
        {data.installed === null && " (Ollama 연결 안 됨)"}
        {data.enabled &&
          data.total != null &&
          ` · 준비 ${data.covered}/${data.total}`}
        {data.pending && " · 준비 중…"}
      </span>
      {data.enabled && missing && !data.pending && (
        <button
          type="button"
          className="text-indigo-600 hover:underline dark:text-indigo-400"
          onClick={() => void semanticIndex(projectId).then(setData)}
        >
          지금 준비하기
        </button>
      )}
      <button
        type="button"
        disabled={busy}
        className="text-indigo-600 hover:underline dark:text-indigo-400"
        onClick={() => void toggle()}
      >
        {data.enabled ? "끄기" : "켜기"}
      </button>
    </p>
  );
}

export function Highlighted({
  text,
  words,
}: {
  text: string;
  words: string[];
}) {
  return (
    <>
      {highlight(text, words).map((p, i) =>
        p.hit ? (
          <mark
            key={i}
            className="rounded bg-amber-100 px-0.5 text-inherit dark:bg-amber-500/25"
          >
            {p.text}
          </mark>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

/** Project-scoped search over documents and meetings, each result with its source location. */
function SemanticBadge({ sim }: { sim?: number | null }) {
  return (
    <Badge className="bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300">
      의미 유사{sim != null ? ` ${Math.round(sim * 100)}%` : ""}
    </Badge>
  );
}

export function SearchPanel({
  projectId,
  onOpenDocument,
}: {
  projectId: string;
  onOpenDocument: (documentId: string, chunkId: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [kinds, setKinds] = useState<SearchKind[]>(["DOCUMENT", "MEETING"]);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [types, setTypes] = useState<FileType[]>([]);
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (e?: FormEvent) => {
    e?.preventDefault();
    if (!query.trim() || !projectId) return;
    setBusy(true);
    setError(null);
    try {
      setResult(
        await search({
          project_id: projectId,
          query: query.trim(),
          kinds,
          date_from: from || undefined,
          date_to: to || undefined,
          file_types: types.length ? types : undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (k: SearchKind) =>
    setKinds((cur) =>
      cur.includes(k)
        ? cur.length > 1
          ? cur.filter((x) => x !== k)
          : cur
        : [...cur, k],
    );
  const words = result?.query_words ?? [];

  return (
    <div className="space-y-4">
      <form onSubmit={run} className="space-y-2">
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            className="field flex-1"
            placeholder="예: 반올림 규칙, 수행봇 일정, CheckMATE 재검증"
            value={query}
            maxLength={300}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="검색어"
          />
          <Button
            type="submit"
            icon="search"
            loading={busy}
            disabled={!query.trim() || !projectId}
          >
            검색
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          {(["DOCUMENT", "MEETING"] as SearchKind[]).map((k) => (
            <label key={k} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={kinds.includes(k)}
                onChange={() => toggle(k)}
              />
              {k === "DOCUMENT" ? "업무 문서" : "회의 기록"}
            </label>
          ))}
          <span className="flex items-center gap-1.5">
            <span className="muted text-xs whitespace-nowrap">기간</span>
            <input
              type="date"
              className="field w-auto py-1 text-xs"
              value={from}
              onChange={(e) => setFrom(e.target.value)}
              aria-label="시작일"
            />
            <span className="muted">~</span>
            <input
              type="date"
              className="field w-auto py-1 text-xs"
              value={to}
              onChange={(e) => setTo(e.target.value)}
              aria-label="종료일"
            />
          </span>
        </div>
        {kinds.includes("DOCUMENT") && (
          <div
            className="flex flex-wrap items-center gap-1.5 text-xs"
            role="group"
            aria-label="문서 유형"
          >
            <span className="muted">문서 유형</span>
            {FILE_TYPES.map((t) => (
              <button
                key={t}
                type="button"
                aria-pressed={types.includes(t)}
                onClick={() =>
                  setTypes((cur) =>
                    cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t],
                  )
                }
                className={
                  types.includes(t)
                    ? "rounded-full border border-indigo-500 bg-indigo-50 px-2 py-0.5 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300"
                    : "rounded-full border border-slate-300 px-2 py-0.5 dark:border-slate-700"
                }
              >
                {FILE_TYPE_LABEL[t]}
              </button>
            ))}
            {types.length > 0 && (
              <button
                type="button"
                className="muted hover:text-indigo-600"
                onClick={() => setTypes([])}
              >
                전체
              </button>
            )}
          </div>
        )}
        <p className="muted text-xs">
          선택한 프로젝트의 문서와 회의만 찾습니다. 기간은 문서 등록일·회의 날짜
          기준입니다. 같은 단어가 들어간 결과를 먼저 보여 주고, 의미 기반 검색이
          켜져 있으면 단어는 달라도 뜻이 비슷한 결과를 뒤에
          덧붙입니다(&lsquo;의미 유사&rsquo; 표시).
        </p>
        {projectId && <SemanticLine projectId={projectId} last={result} />}
      </form>
      {error && <Alert title="검색하지 못했습니다.">{error}</Alert>}
      {result && (
        <div className="space-y-5">
          {result.note && <Alert tone="info">{result.note}</Alert>}
          {result.semantic === "UNAVAILABLE" && (
            <Alert tone="warning">
              로컬 임베딩 모델에 연결하지 못해 단어 검색 결과만 표시합니다.
            </Alert>
          )}
          {!result.note && words.length > 0 && (
            <p className="muted text-xs">
              검색한 단어: {words.join(", ")} · 문서 단락{" "}
              {result.searched_documents}개 · 회의 {result.searched_meetings}건
              대상
            </p>
          )}
          {kinds.includes("DOCUMENT") && (
            <section>
              <h3 className="mb-2 text-sm font-semibold">
                업무 문서 ({result.documents.length})
              </h3>
              {result.documents.length ? (
                <ul className="space-y-2">
                  {result.documents.map((h) => (
                    <li
                      key={h.chunk_id}
                      className="rounded-lg border border-slate-200 px-3.5 py-2.5 dark:border-slate-800"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            onOpenDocument(h.document_id, h.chunk_id)
                          }
                          className="text-left text-sm font-medium hover:text-indigo-600 dark:hover:text-indigo-400"
                        >
                          <Icon
                            name="file"
                            className="mr-1 inline h-3.5 w-3.5"
                          />
                          {h.document_title}
                          <span className="muted ml-1.5 text-xs font-normal">
                            · {h.location_label}
                          </span>
                        </button>
                        <span className="muted text-xs">
                          {h.match === "SEMANTIC" && (
                            <SemanticBadge sim={h.similarity} />
                          )}{" "}
                          {FILE_TYPE_LABEL[h.file_type]}
                        </span>
                      </div>
                      <p className="mt-1 text-sm break-words">
                        <Highlighted text={h.snippet} words={h.matched} />
                      </p>
                      {h.match !== "SEMANTIC" && (
                        <p className="muted mt-1 text-xs">
                          일치: {h.matched.join(", ")}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                !result.note && (
                  <p className="muted text-sm">
                    일치하는 문서 내용이 없습니다.
                  </p>
                )
              )}
            </section>
          )}
          {kinds.includes("MEETING") && (
            <section>
              <h3 className="mb-2 text-sm font-semibold">
                회의 기록 ({result.meetings.length})
              </h3>
              {result.meetings.length ? (
                <ul className="space-y-2">
                  {result.meetings.map((h) => (
                    <li
                      key={`${h.meeting_id}:${h.source_record_id}`}
                      className="rounded-lg border border-slate-200 px-3.5 py-2.5 dark:border-slate-800"
                    >
                      <div className="flex flex-wrap items-center gap-2 text-sm">
                        <Link
                          href={meetingHitHref(h)}
                          className="font-medium hover:text-indigo-600 dark:hover:text-indigo-400"
                        >
                          {formatDate(h.meeting_date)} · {h.meeting_title}
                        </Link>
                        <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {h.source_label}
                        </Badge>
                        {/^\d{2}:\d{2}:\d{2}$/.test(h.timestamp) && (
                          <span className="muted font-mono text-xs">
                            {h.timestamp}
                          </span>
                        )}
                        {h.match === "SEMANTIC" && (
                          <SemanticBadge sim={h.similarity} />
                        )}
                      </div>
                      <p className="mt-1 text-sm break-words">
                        <Highlighted text={h.snippet} words={h.matched} />
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                !result.note && (
                  <p className="muted text-sm">
                    일치하는 회의 기록이 없습니다.
                  </p>
                )
              )}
            </section>
          )}
        </div>
      )}
    </div>
  );
}

/** Document rows with status, reindex, download and delete (with confirmation). */
export function DocumentTable({
  docs,
  showProject,
  onOpen,
  onChanged,
  onRemoved,
}: {
  docs: KnowledgeDocument[];
  showProject?: boolean;
  onOpen: (id: string) => void;
  onChanged: (d: KnowledgeDocument) => void;
  onRemoved: (id: string) => void;
}) {
  const [confirm, setConfirm] = useState<KnowledgeDocument | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const act = async (id: string, fn: () => Promise<void>) => {
    setBusy(id);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  if (!docs.length)
    return (
      <EmptyState
        icon="file"
        title="등록된 업무 문서가 없습니다."
        description="PDF·DOCX·XLSX·PPTX·TXT·MD 문서를 등록하면 프로젝트 안에서 검색할 수 있습니다."
      />
    );
  return (
    <>
      {error && <Alert title="처리하지 못했습니다.">{error}</Alert>}
      <ul className="divide-y divide-slate-200 dark:divide-slate-800">
        {docs.map((d) => (
          <li
            key={d.id}
            className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="min-w-0">
              <button
                type="button"
                onClick={() => onOpen(d.id)}
                className="text-left text-sm font-medium break-words hover:text-indigo-600 dark:hover:text-indigo-400"
              >
                {d.title}
              </button>
              <p className="muted mt-0.5 text-xs break-words">
                {showProject && (
                  <span className="mr-1">
                    {d.project_name ?? "프로젝트 없음"} ·
                  </span>
                )}
                {FILE_TYPE_LABEL[d.file_type]} · {formatBytes(d.size_bytes)}
                {d.text_status === "EXTRACTED" &&
                  ` · 단락 묶음 ${d.chunk_count}개`}{" "}
                · 등록 {formatDateTime(d.uploaded_at)}
                {d.meeting_title && ` · 관련 회의: ${d.meeting_title}`}
              </p>
              {d.status_message && d.text_status !== "PENDING" && (
                <p className="mt-0.5 text-xs text-amber-700 dark:text-amber-300">
                  {d.status_message}
                </p>
              )}
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5">
              <TextStatusBadge status={d.text_status} />
              <a
                href={downloadUrl(d.id)}
                className="rounded p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
                title="원본 내려받기"
                aria-label={`${d.title} 내려받기`}
              >
                <Icon name="download" />
              </a>
              {d.text_status !== "PENDING" && (
                <button
                  type="button"
                  className="rounded p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-slate-800"
                  title="다시 색인"
                  aria-label={`${d.title} 다시 색인`}
                  disabled={busy === d.id}
                  onClick={() =>
                    void act(d.id, async () =>
                      onChanged(await reindexDocument(d.id)),
                    )
                  }
                >
                  <Icon name="refresh" />
                </button>
              )}
              <button
                type="button"
                className="rounded p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-500/10"
                title="삭제"
                aria-label={`${d.title} 삭제`}
                onClick={() => setConfirm(d)}
              >
                <Icon name="trash" />
              </button>
            </div>
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={!!confirm}
        title="문서를 삭제할까요?"
        tone="danger"
        confirmLabel="삭제"
        loading={!!confirm && busy === confirm.id}
        onCancel={() => setConfirm(null)}
        onConfirm={() =>
          confirm &&
          void act(confirm.id, async () => {
            await deleteDocument(confirm.id);
            onRemoved(confirm.id);
            setConfirm(null);
          })
        }
      >
        &lsquo;{confirm?.title}&rsquo; 원본 파일과 검색 색인이 이 Mac에서
        삭제됩니다. 되돌릴 수 없습니다. 회의록과 다른 문서에는 영향이 없습니다.
      </ConfirmDialog>
    </>
  );
}
