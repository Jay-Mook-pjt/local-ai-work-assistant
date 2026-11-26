"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { BriefingStatusBadge } from "@/components/briefing/BriefingDialogs";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, LinkButton, Loading, Spinner, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { SECTION_ORDER, citedRefs, isEmptyBriefing } from "@/lib/briefing";
import { KIND_LABEL, sourceHref } from "@/lib/chat";
import { formatDateTime } from "@/lib/format";
import { NotFoundError } from "@/services/api";
import { deleteBriefing, getBriefing, regenerateBriefing } from "@/services/briefings";
import type { BriefingItem, BriefingSource } from "@/types/briefing";

function Refs({ refs, onRef }: { refs: string[]; onRef: (r: string) => void }) {
  return (
    <>
      {refs.map((r) => (
        <button
          key={r}
          type="button"
          onClick={() => onRef(r)}
          className="mx-0.5 rounded bg-indigo-50 px-1 font-mono text-[11px] text-indigo-700 hover:bg-indigo-100 dark:bg-indigo-500/15 dark:text-indigo-300"
          title="근거 기록 보기"
        >
          {r}
        </button>
      ))}
    </>
  );
}

function Items({ items, onRef, empty }: { items: BriefingItem[]; onRef: (r: string) => void; empty: string }) {
  if (!items.length) return <p className="muted text-sm">{empty}</p>;
  return (
    <ul className="space-y-1.5 text-sm">
      {items.map((it, i) => (
        <li key={i} className="break-words">
          {it.tag && <Badge className="mr-1 bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{it.tag}</Badge>}
          {it.text}
          <Refs refs={it.refs} onRef={onRef} />
        </li>
      ))}
    </ul>
  );
}

function Sources({ sources, cited, focus }: { sources: BriefingSource[]; cited: string[]; focus: string | null }) {
  const ordered = [...sources].sort((a, b) => Number(a.ref.slice(1)) - Number(b.ref.slice(1)));
  return (
    <ul className="space-y-1.5">
      {ordered.map((s) => {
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
              {s.date && <span className="muted tabular-nums">{s.date}</span>}
              {!cited.includes(s.ref) && <span className="muted">(인용 안 됨)</span>}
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
            <p className="muted mt-0.5 break-words whitespace-pre-line">{s.text}</p>
          </li>
        );
      })}
    </ul>
  );
}

function BriefingView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data, error } = useAsync(() => getBriefing(id), [id], { pollMs: 2000, shouldPoll: (d) => d?.status === "PENDING" });
  const [focus, setFocus] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<null | "delete">(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  if (error instanceof NotFoundError)
    return <EmptyState icon="alert" title="브리핑을 찾을 수 없습니다." action={<LinkButton href="/projects" variant="secondary">프로젝트 목록</LinkButton>} />;
  if (error) return <Alert title="브리핑을 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;

  const sections = data.content?.sections ?? {};
  const keys = [...SECTION_ORDER.filter((k) => k in sections), ...Object.keys(sections).filter((k) => !(SECTION_ORDER as readonly string[]).includes(k))];
  const cited = citedRefs(data);
  const ai = data.content?.ai;
  const showRef = (ref: string) => {
    setFocus(ref);
    requestAnimationFrame(() => {
      document.getElementById(`src-${ref}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  };
  const regenerate = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const nb = await regenerateBriefing(id);
      router.push(`/briefings/${nb.id}`);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };
  const remove = async () => {
    setBusy(true);
    try {
      await deleteBriefing(id);
      router.push(`/projects/${data.project_id}?tab=briefings`);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      setConfirm(null);
      setBusy(false);
    }
  };

  return (
    <>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={`/projects/${data.project_id}?tab=briefings`} className="muted text-xs hover:text-indigo-600">
            ← {data.project_name ?? "프로젝트"} 브리핑 목록
          </Link>
          <h1 className="mt-1 text-xl font-semibold break-words">회의 사전 브리핑 · {data.scheduled_date ?? "날짜 미정"}</h1>
          <p className="muted mt-1 text-xs break-words">
            {data.project_name}
            {data.meeting_id && (
              <>
                {" · 회의 "}
                <Link href={`/meetings/${data.meeting_id}`} className="hover:text-indigo-600">
                  {data.meeting_title}
                </Link>
              </>
            )}
            {data.agenda.length > 0 && ` · 안건: ${data.agenda.join(", ")}`}
            {data.attendees.length > 0 && ` · 참석자: ${data.attendees.join(", ")}`}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <BriefingStatusBadge b={data} />
            <span className="muted text-xs">
              {formatDateTime(data.created_at)} 작성{data.created_by && ` · ${data.created_by}`}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" icon="refresh" loading={busy && !confirm} disabled={data.status === "PENDING"} onClick={regenerate}>
            현재 기록으로 다시 만들기
          </Button>
          <Button variant="secondary" icon="trash" onClick={() => setConfirm("delete")}>
            삭제
          </Button>
        </div>
      </div>

      <div className="space-y-3">
        {data.stale && (
          <Alert tone="warning" title="이 브리핑을 만든 뒤 프로젝트 기록이 바뀌었습니다.">
            최신 내용을 보려면 &lsquo;현재 기록으로 다시 만들기&rsquo;를 누르세요. 지금 브리핑은 그대로 보관됩니다.
          </Alert>
        )}
        {data.notes?.map((n) => (
          <Alert key={n} tone="info">
            {n}
          </Alert>
        ))}
        {actionError && <Alert title="작업에 실패했습니다.">{actionError}</Alert>}
      </div>

      <div className="mt-5 grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="min-w-0 space-y-6">
          <Card
            title={
              <span className="inline-flex items-center gap-2">
                AI 제안 <Badge className="bg-violet-100 text-violet-800 dark:bg-violet-500/15 dark:text-violet-300">로컬 AI · 근거 확인됨</Badge>
              </span>
            }
          >
            {data.status === "PENDING" ? (
              <p className="muted flex items-center gap-2 text-sm">
                <Spinner className="h-4 w-4" /> 로컬 AI가 확인 질문과 추천 안건을 작성하고 있습니다…
              </p>
            ) : (
              <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                <section>
                  <h3 className="mb-2 text-sm font-semibold">확인할 질문</h3>
                  <Items items={ai?.questions ?? []} onRef={showRef} empty="근거를 확인한 질문이 없습니다." />
                </section>
                <section>
                  <h3 className="mb-2 text-sm font-semibold">추천 안건</h3>
                  <Items items={ai?.agenda ?? []} onRef={showRef} empty="근거를 확인한 안건이 없습니다." />
                </section>
              </div>
            )}
            <p className="muted mt-3 text-xs">AI 제안은 참고용입니다. 근거 번호가 실제 기록을 가리키는 항목만 남겼고, 기록에 없는 날짜가 들어간 항목은 뺐습니다.</p>
          </Card>

          {isEmptyBriefing(data) && data.status !== "PENDING" ? (
            <Card>
              <EmptyState icon="file" title="이 날짜 이전의 프로젝트 기록이 없습니다." description="회의록·업무·문서가 쌓이면 브리핑 내용이 채워집니다." />
            </Card>
          ) : (
            keys.map((k) => (
              <Card key={k} title={<span>{sections[k].title} <span className="muted text-xs font-normal">(기록 그대로)</span></span>}>
                <Items items={sections[k].items} onRef={showRef} empty="해당 기록이 없습니다." />
              </Card>
            ))
          )}
        </div>
        <div className="min-w-0">
          <Card title={`근거 기록 ${data.sources?.length ?? 0}건`} className="xl:sticky xl:top-4">
            {data.sources?.length ? <Sources sources={data.sources} cited={cited} focus={focus} /> : <p className="muted text-sm">근거 기록이 없습니다.</p>}
          </Card>
        </div>
      </div>

      <ConfirmDialog open={confirm === "delete"} title="브리핑 삭제" confirmLabel="삭제" tone="danger" loading={busy} onConfirm={remove} onCancel={() => setConfirm(null)}>
        이 브리핑을 삭제합니다. 프로젝트 기록(회의·업무·문서)은 바뀌지 않습니다.
      </ConfirmDialog>
    </>
  );
}

export default function BriefingPage() {
  return (
    <Suspense fallback={<Loading />}>
      <BriefingView />
    </Suspense>
  );
}
