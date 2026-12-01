"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { CitedText, SourceList } from "@/components/common/Cited";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Field, LinkButton, Loading, Spinner, cx } from "@/components/common/ui";
import { ReportStatus } from "@/components/report/ReportList";
import { useAsync } from "@/hooks/useAsync";
import { formatDateTime } from "@/lib/format";
import { ORIGIN_LABEL, sameSections } from "@/lib/report";
import { NotFoundError } from "@/services/api";
import { deleteReport, editReport, exportUrl, finalizeReport, getReport, listVersions, regenerateReport, reopenReport, restoreVersion } from "@/services/reports";
import { isPersonal, type ReportSection, type ReportTable } from "@/types/report";

type Confirm = null | "regenerate" | "finalize" | "reopen" | "delete" | { restore: number };

function Tables({ tables }: { tables: ReportTable[] }) {
  return (
    <>
      {tables.map((t) => (
        <section key={t.title} className="space-y-1.5">
          <h3 className="text-sm font-semibold">
            {t.title} <span className="muted text-xs font-normal">(기록에서 그대로 만든 표)</span>
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] border-collapse text-xs">
              <thead>
                <tr>
                  {t.columns.map((c) => (
                    <th key={c} className="border border-border bg-surface-muted px-2 py-1.5 text-left font-medium">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {t.rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((c, j) => (
                      <td key={j} className="border border-border px-2 py-1.5 align-top break-words">
                        {c}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
    </>
  );
}

function ReportView() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [viewing, setViewing] = useState<number | null>(null);
  const { data, error, setData, reload } = useAsync(() => getReport(id, viewing ?? undefined), [id, viewing], {
    pollMs: 2000,
    shouldPoll: (d) => d?.generation === "PENDING",
  });
  const { data: versions, reload: reloadVersions } = useAsync(() => listVersions(id), [id, data?.current_version]);
  const [editing, setEditing] = useState<ReportSection[] | null>(null);
  const [title, setTitle] = useState("");
  const [note, setNote] = useState("");
  const [focus, setFocus] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  if (error instanceof NotFoundError)
    return <EmptyState icon="alert" title="보고서를 찾을 수 없습니다." action={<LinkButton href="/reports" variant="secondary">목록으로</LinkButton>} />;
  if (error) return <Alert title="보고서를 불러오지 못했습니다.">{error.message}</Alert>;
  if (!data) return <Loading />;

  const v = data.version;
  const isOld = viewing !== null && viewing !== data.current_version;
  const final = data.status === "FINAL";
  // PHASE 8: only the actions this user may take; a personal report is "submitted" rather than "finalized"
  const personal = isPersonal(data.kind);
  const canEdit = data.can_edit !== false;
  const canFinal = data.can_finalize !== false;
  const mine = personal && canFinal; // the author (a PM / PL reading a submitted one goes back to the report list)
  const act = async (fn: () => Promise<unknown>, after?: () => void) => {
    setBusy(true);
    setActionError(null);
    try {
      await fn();
      after?.();
      setConfirm(null);
      reload();
      reloadVersions();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      setConfirm(null);
    } finally {
      setBusy(false);
    }
  };
  const showRef = (ref: string) => {
    setFocus(ref);
    requestAnimationFrame(() => document.getElementById(`src-${ref}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  };
  const save = () =>
    editing &&
    v &&
    act(async () => {
      const saved = await editReport(id, { sections: editing, title: title.trim() !== data.title ? title.trim() : undefined, note, base_version: data.current_version });
      setData(saved);
    }, () => (setEditing(null), setNote("")));

  return (
    <>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link href={mine ? "/me/reports" : "/reports"} className="muted text-xs hover:text-primary">
            {mine ? "← 내 업무보고" : "← 보고서 목록"}
          </Link>
          <h1 className="mt-1 text-xl font-semibold break-words">{data.title}</h1>
          <p className="muted mt-1 text-xs">
            {data.kind_label} · {data.project_name ?? (data.project_ids?.length ? `프로젝트 ${data.project_ids.length}개` : "전체 프로젝트")}
            {(data.period_start || data.period_end) && ` · ${data.period_start ?? "?"} ~ ${data.period_end ?? "?"}`}
            {data.template_name && ` · 템플릿 ‘${data.template_name}’`}
            {data.assignee && ` · 담당 ${data.assignee}`}
            {data.topic && ` · 주제 ${data.topic}`}
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <ReportStatus r={data} />
            {v && (
              <span className="muted text-xs">
                {isOld ? `이전 버전 v${v.version} 보는 중` : `v${v.version}`} · {ORIGIN_LABEL[v.origin]} ({v.created_by === "ai" ? "AI" : v.created_by}) · {formatDateTime(v.created_at)}
                {v.note && ` · “${v.note}”`}
              </span>
            )}
          </div>
        </div>
        {v && !editing && (
          <div className="flex flex-wrap gap-2">
            <a href={exportUrl(id, "docx", isOld ? v.version : undefined)} className="inline-flex items-center gap-1 rounded-lg border border-border-strong px-3 py-2 text-sm hover:bg-surface-muted">
              DOCX
            </a>
            <a href={exportUrl(id, "pdf", isOld ? v.version : undefined)} className="inline-flex items-center gap-1 rounded-lg border border-border-strong px-3 py-2 text-sm hover:bg-surface-muted">
              PDF
            </a>
            {isOld ? (
              <>
                {!final && canEdit && (
                  <Button variant="secondary" onClick={() => setConfirm({ restore: v.version })}>
                    이 버전으로 되돌리기
                  </Button>
                )}
                <Button variant="ghost" onClick={() => setViewing(null)}>
                  최신 버전 보기
                </Button>
              </>
            ) : final ? (
              <>
                {!personal && (
                  <LinkButton href={`/emails?report=${id}`} icon="mail">
                    메일로 보내기
                  </LinkButton>
                )}
                {canFinal && (
                  <Button variant="secondary" onClick={() => setConfirm("reopen")}>
                    {personal ? "제출 취소" : "확정 해제"}
                  </Button>
                )}
              </>
            ) : (
              <>
                {canEdit && (
                  <>
                    <Button variant="secondary" icon="edit" onClick={() => (setEditing(v.content.sections.map((s) => ({ ...s }))), setTitle(data.title))} disabled={data.generation === "PENDING"}>
                      수정
                    </Button>
                    <Button variant="secondary" icon="refresh" onClick={() => setConfirm("regenerate")} disabled={data.generation === "PENDING"}>
                      다시 생성
                    </Button>
                  </>
                )}
                {canFinal && (
                  <Button onClick={() => setConfirm("finalize")} disabled={data.generation === "PENDING"}>
                    {personal ? "제출" : "확정"}
                  </Button>
                )}
              </>
            )}
            {canFinal && <Button variant="ghost" icon="trash" onClick={() => setConfirm("delete")} aria-label="보고서 삭제" />}
          </div>
        )}
      </div>

      {actionError && <Alert title="처리하지 못했습니다.">{actionError}</Alert>}
      {personal && (
        <p className="muted mb-3 text-xs">
          {data.owner_name ? `${data.owner_name}의 업무보고입니다. ` : ""}실적은 작성자 본인의 기록(WBS · 결함 · 테스트 수행 · 회의 업무 상태 변경 · 업무 기록)만 근거로 하며, 근거가 없는 줄은 ‘근거 없음’으로 표시됩니다.
          {final ? " 제출되어 프로젝트 PM · PL이 읽을 수 있습니다." : " 제출하기 전에는 작성자만 볼 수 있습니다."}
        </p>
      )}
      {data.generation === "PENDING" && (
        <div className="mb-4 flex items-center gap-2 rounded-lg border border-primary/40 bg-primary-subtle px-4 py-3 text-sm text-primary">
          <Spinner className="h-4 w-4" /> 기록을 모아 초안을 작성하는 중입니다. 이 Mac의 로컬 AI로 보통 10~40초 걸리며, 회의 분석이 진행 중이면 그 뒤에 시작합니다.
        </div>
      )}
      {data.generation === "FAILED" && data.generation_message && <Alert title="초안을 만들지 못했습니다.">{data.generation_message}</Alert>}

      <div className="grid gap-5 xl:grid-cols-[1fr_16rem]">
        <div className="min-w-0 space-y-5">
          {v ? (
            <Card>
              <div className="space-y-5">
                {!isOld && v.origin !== "USER" && data.status === "DRAFT" && (
                  <Alert tone="warning">AI가 기록으로 만든 초안입니다. [S#] 근거와 대조해 확인하고 필요하면 수정한 뒤 {personal ? "제출" : "확정"}하세요.</Alert>
                )}
                {!!v.notes?.length && (
                  <details className="rounded-lg bg-warning-subtle px-3 py-2 text-xs text-warning-text">
                    <summary className="cursor-pointer">확인할 점 {v.notes.length}건</summary>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">
                      {v.notes.map((n, i) => (
                        <li key={i}>{n}</li>
                      ))}
                    </ul>
                  </details>
                )}
                {editing ? (
                  <div className="space-y-4">
                    <Field label="보고서 제목" htmlFor="rt">
                      <input id="rt" className="field" maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)} />
                    </Field>
                    {editing.map((s, i) => (
                      <Field key={s.key} label={s.title} htmlFor={`sec-${s.key}`} hint="[S#]는 근거 번호입니다. 지우면 그 줄은 근거 없이 표시됩니다.">
                        <textarea
                          id={`sec-${s.key}`}
                          className="field min-h-[8rem] font-mono text-xs"
                          value={s.body}
                          onChange={(e) => setEditing(editing.map((x, j) => (j === i ? { ...x, body: e.target.value } : x)))}
                        />
                      </Field>
                    ))}
                    <Field label="변경 메모 (선택)" htmlFor="rn">
                      <input id="rn" className="field" maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="예: 완료 업무 문구 수정" />
                    </Field>
                    <div className="flex gap-2">
                      <Button onClick={() => void save()} loading={busy} disabled={sameSections(editing, v.content.sections) && title.trim() === data.title}>
                        새 버전으로 저장
                      </Button>
                      <Button variant="secondary" onClick={() => setEditing(null)} disabled={busy}>
                        취소
                      </Button>
                    </div>
                    <p className="muted text-xs">저장하면 v{data.current_version + 1}이 생기고, 지금 버전은 이력에 그대로 남습니다. 표는 기록에서 만든 것이라 수정하지 않습니다.</p>
                  </div>
                ) : (
                  v.content.sections.map((s) => (
                    <section key={s.key}>
                      <h2 className="mb-1.5 text-base font-semibold">{s.title}</h2>
                      <CitedText text={s.body} onRef={showRef} />
                    </section>
                  ))
                )}
                {!editing && <Tables tables={v.content.tables} />}
                {!editing && v.sources.length > 0 && <SourceList sources={v.sources} content={v.content.sections.map((s) => s.body).join("\n")} focus={focus} />}
              </div>
            </Card>
          ) : (
            data.generation !== "PENDING" && <EmptyState icon="file" title="아직 초안이 없습니다." />
          )}
        </div>
        <aside className="card h-fit p-4">
          <h2 className="mb-2 text-sm font-semibold">버전 이력</h2>
          {!versions?.length && <p className="muted text-xs">버전이 없습니다.</p>}
          <ol className="space-y-1">
            {versions?.map((x) => (
              <li key={x.version}>
                <button
                  type="button"
                  onClick={() => setViewing(x.version === data.current_version ? null : x.version)}
                  className={cx(
                    "w-full rounded-lg px-2.5 py-1.5 text-left text-xs",
                    (viewing ?? data.current_version) === x.version ? "bg-primary-subtle text-primary" : "hover:bg-surface-muted",
                  )}
                >
                  <span className="font-medium">v{x.version}</span> · {ORIGIN_LABEL[x.origin]}
                  {x.version === data.current_version && <Badge className="ml-1 bg-surface-muted text-foreground-secondary">현재</Badge>}
                  <span className="muted block">
                    {x.created_by === "ai" ? "AI" : x.created_by} · {formatDateTime(x.created_at)}
                  </span>
                  {x.note && <span className="muted block truncate">“{x.note}”</span>}
                </button>
              </li>
            ))}
          </ol>
        </aside>
      </div>

      <ConfirmDialog
        open={confirm !== null}
        title={
          confirm === "regenerate" ? "AI 초안을 다시 만들까요?" : confirm === "finalize" ? (personal ? "업무보고를 제출할까요?" : "보고서를 확정할까요?") : confirm === "reopen" ? (personal ? "제출을 취소할까요?" : "확정을 해제할까요?") : confirm === "delete" ? "보고서를 삭제할까요?" : "이 버전으로 되돌릴까요?"
        }
        tone={confirm === "delete" ? "danger" : "primary"}
        confirmLabel={confirm === "delete" ? "삭제" : "확인"}
        loading={busy}
        onCancel={() => setConfirm(null)}
        onConfirm={() => {
          if (confirm === "regenerate") void act(() => regenerateReport(id, true));
          else if (confirm === "finalize") void act(() => finalizeReport(id));
          else if (confirm === "reopen") void act(() => reopenReport(id));
          else if (confirm === "delete") void act(() => deleteReport(id), () => router.push(mine ? "/me/reports" : "/reports"));
          else if (confirm) void act(() => restoreVersion(id, confirm.restore), () => setViewing(null));
        }}
      >
        {confirm === "regenerate" && "최신 기록으로 새 AI 초안을 만들어 새 버전으로 추가합니다. 지금까지의 버전(사용자 수정 포함)은 이력에 그대로 남습니다."}
        {confirm === "finalize" &&
          (personal
            ? "제출하면 프로젝트 PM · PL이 읽을 수 있고, 수정·다시 생성은 할 수 없습니다(제출 취소로 되돌릴 수 있습니다). 제출은 감사 로그에 기록됩니다."
            : "확정하면 수정·다시 생성을 할 수 없습니다(확정 해제로 되돌릴 수 있습니다). 확정은 감사 로그에 기록됩니다.")}
        {confirm === "reopen" && "다시 초안 상태가 되어 수정할 수 있습니다. 감사 로그에 기록됩니다."}
        {confirm === "delete" && "모든 버전이 함께 삭제되며 되돌릴 수 없습니다. 회의록·업무 등 원본 기록에는 영향이 없습니다."}
        {typeof confirm === "object" && confirm && `v${confirm.restore}의 내용으로 새 버전을 만듭니다. 지금 버전은 이력에 남습니다.`}
      </ConfirmDialog>
    </>
  );
}

export default function ReportPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ReportView />
    </Suspense>
  );
}
