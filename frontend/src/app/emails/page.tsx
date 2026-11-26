"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { Icon } from "@/components/common/Icon";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Field, Loading, PageHeader, Tabs } from "@/components/common/ui";
import { ContactPicker } from "@/components/mail/ContactPicker";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { parseEmailList } from "@/lib/emailDraft";
import { formatBytes, formatDateTime } from "@/lib/format";
import { KIND_LABEL, addAddress, insertSummary } from "@/lib/mail";
import { createContact, deleteContact, listContacts, mailDraft, mailHistory, mailPreview, mailSend, mailSummary, updateContact } from "@/services/mail";
import { listReports } from "@/services/reports";
import type { Contact, MailCompose, MailDraft, MailKind, MailPreview } from "@/types/mail";

const ID = /^[0-9a-f]{32}$/;
type Tab = "compose" | "contacts" | "history";

// ---- compose -------------------------------------------------------------------------------------

function Compose({ initialReport, initialProject }: { initialReport: string | null; initialProject: string | null }) {
  const [kind, setKind] = useState<MailKind>(initialReport ? "REPORT" : "PROJECT_STATUS");
  const [reportId, setReportId] = useState(initialReport ?? "");
  const [projectId, setProjectId] = useState(initialProject ?? "");
  const { data: finals } = useAsync(() => listReports({ status: "FINAL" }), []);
  const source = kind === "REPORT" ? (reportId ? { kind, report_id: reportId } : null) : projectId ? { kind, project_id: projectId } : null;
  return (
    <div className="space-y-4">
      <Card>
        <div className="grid gap-3 md:grid-cols-[14rem_1fr]">
          <Field label="메일 종류" htmlFor="m-kind">
            <select id="m-kind" className="field" value={kind} onChange={(e) => setKind(e.target.value as MailKind)}>
              <option value="PROJECT_STATUS">프로젝트 진행 현황</option>
              <option value="REPORT">보고서 공유</option>
            </select>
          </Field>
          {kind === "REPORT" ? (
            <Field label="보고서" required htmlFor="m-report" hint="확정된 보고서만 보낼 수 있습니다. 회의록 메일은 회의 화면의 ‘문서 · 이메일’ 탭에서 보냅니다.">
              <select id="m-report" className="field" value={reportId} onChange={(e) => setReportId(e.target.value)}>
                <option value="">보고서 선택</option>
                {finals?.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.title}
                  </option>
                ))}
              </select>
            </Field>
          ) : (
            <Field label="프로젝트" required htmlFor="m-project" hint="본문은 현재 DB 기록(진행 중 업무·결정·이슈)으로 만듭니다.">
              <ProjectSelect id="m-project" value={projectId} onChange={setProjectId} emptyLabel="프로젝트 선택" />
            </Field>
          )}
        </div>
      </Card>
      {source ? <Editor key={JSON.stringify(source)} source={source} /> : <p className="muted text-sm">보낼 대상을 고르세요.</p>}
    </div>
  );
}

function Editor({ source }: { source: { kind: MailKind; report_id?: string; project_id?: string } }) {
  const { data: draft, error } = useAsync(() => mailDraft(source), [JSON.stringify(source)]);
  if (error) return <Alert title="메일 초안을 만들 수 없습니다.">{error.message}</Alert>;
  if (!draft) return <Loading />;
  return <EditorForm source={source} draft={draft} />;
}

function EditorForm({ source, draft }: { source: { kind: MailKind; report_id?: string; project_id?: string }; draft: MailDraft }) {
  const [to, setTo] = useState(() => draft.suggested.map((c) => c.email).join(", "));
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [files, setFiles] = useState<string[]>(() => draft.attachments.filter((a) => a.key.startsWith("report:") && a.key.endsWith(":pdf")).slice(0, 1).map((a) => a.key));
  const [summary, setSummary] = useState<string | null>(null);
  const [summaryNotes, setSummaryNotes] = useState<string[]>([]);
  const [preview, setPreview] = useState<MailPreview | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState<null | "summary" | "preview" | "send">(null);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);
  const toList = parseEmailList(to);
  const ccList = parseEmailList(cc);
  const projectId = source.project_id ?? null;
  const compose = (): MailCompose => ({ ...source, to: toList.valid, cc: ccList.valid, subject, body, attachments: files });
  const knownSize = draft.attachments.filter((a) => files.includes(a.key)).reduce((n, a) => n + (a.size ?? 0), 0);
  const canPreview = toList.valid.length > 0 && !toList.invalid.length && !ccList.invalid.length && subject.trim() && body.trim();

  const run = async (kind: "summary" | "preview" | "send", fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (sent) return <Alert tone="success" title={sent}>발송 결과는 ‘발송 이력’ 탭에서 확인할 수 있습니다.</Alert>;
  return (
    <Card title={preview ? "발송 전 확인 — 아래 내용 그대로 보냅니다" : "메일 작성"}>
      {!draft.smtp_ready && <Alert tone="warning" title="메일 서버가 설정되지 않아 발송할 수 없습니다.">{draft.smtp_problem}</Alert>}
      {error && <Alert title="처리하지 못했습니다.">{error}</Alert>}
      {!preview ? (
        <div className="space-y-4">
          <Field label="받는 사람" required htmlFor="m-to" hint="쉼표로 여러 명" error={toList.invalid.length ? `잘못된 주소: ${toList.invalid.join(", ")}` : undefined}>
            <input id="m-to" className="field" value={to} onChange={(e) => setTo(e.target.value)} placeholder="name@company.com" autoComplete="off" />
            <ContactPicker projectId={projectId} onPick={(e) => setTo(addAddress(to, e))} />
          </Field>
          <Field label="참조 (CC)" htmlFor="m-cc" error={ccList.invalid.length ? `잘못된 주소: ${ccList.invalid.join(", ")}` : undefined}>
            <input id="m-cc" className="field" value={cc} onChange={(e) => setCc(e.target.value)} autoComplete="off" />
            <ContactPicker projectId={projectId} onPick={(e) => setCc(addAddress(cc, e))} label="연락처에서 참조 추가" />
          </Field>
          <Field label="제목" required htmlFor="m-subject">
            <input id="m-subject" className="field" maxLength={300} value={subject} onChange={(e) => setSubject(e.target.value)} />
          </Field>
          <Field label="본문" required htmlFor="m-body" hint="기록으로 만든 초안입니다. 받는 사람에게 맞게 고쳐 쓰세요.">
            <textarea id="m-body" className="field min-h-[18rem] font-mono text-xs leading-relaxed" value={body} onChange={(e) => setBody(e.target.value)} />
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              loading={busy === "summary"}
              onClick={() =>
                void run("summary", async () => {
                  const r = await mailSummary(source);
                  setBody(insertSummary(body, r.summary, summary));
                  setSummary(r.summary);
                  setSummaryNotes(r.notes);
                })
              }
            >
              AI 요약 문장 넣기
            </Button>
            <span className="muted text-xs">초안 내용으로 이 Mac의 로컬 AI가 2~4문장 요약을 써서 인사말 뒤에 넣습니다. 보내기 전에 꼭 확인하세요.</span>
          </div>
          {summaryNotes.length > 0 && <Alert tone="warning">{summaryNotes.join(" ")}</Alert>}
          <Field label="첨부파일" htmlFor="m-files" hint={`모두 ${draft.max_attachment_mb}MB 이하. 보고서 파일은 보낼 때 현재 확정 버전으로 만듭니다.`}>
            {draft.attachments.length ? (
              <ul id="m-files" className="space-y-1.5">
                {draft.attachments.map((a) => (
                  <li key={a.key}>
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-indigo-600"
                        checked={files.includes(a.key)}
                        onChange={(e) => setFiles(e.target.checked ? [...files, a.key] : files.filter((k) => k !== a.key))}
                      />
                      <span className="min-w-0 break-words">{a.label}</span>
                      <span className="muted text-xs whitespace-nowrap">{a.size != null ? formatBytes(a.size) : "보낼 때 생성"}</span>
                    </label>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted text-sm">첨부할 수 있는 파일이 없습니다.</p>
            )}
            {knownSize > 0 && <p className="muted mt-1 text-xs">선택한 문서 {formatBytes(knownSize)}</p>}
          </Field>
          <Button icon="mail" disabled={!canPreview} loading={busy === "preview"} onClick={() => void run("preview", async () => setPreview(await mailPreview(compose())))}>
            미리보기
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          {preview.warnings.map((w) => (
            <Alert key={w} tone="warning">
              {w}
            </Alert>
          ))}
          <dl className="grid grid-cols-[5rem_1fr] gap-x-3 gap-y-1.5 text-sm">
            <dt className="muted">보내는 사람</dt>
            <dd className="break-words">{preview.sender ?? "-"}</dd>
            <dt className="muted">받는 사람</dt>
            <dd className="break-words">{preview.to.join(", ")}</dd>
            {preview.cc.length > 0 && (
              <>
                <dt className="muted">참조</dt>
                <dd className="break-words">{preview.cc.join(", ")}</dd>
              </>
            )}
            <dt className="muted">제목</dt>
            <dd className="font-medium break-words">{preview.subject}</dd>
            <dt className="muted">첨부</dt>
            <dd className="break-words">{preview.attachments.length ? preview.attachments.map((a) => a.name).join(", ") : "없음"}</dd>
          </dl>
          <pre className="max-h-96 overflow-auto rounded-lg border border-slate-200 bg-slate-50 p-4 font-sans text-sm whitespace-pre-wrap dark:border-slate-800 dark:bg-slate-800/50">{preview.body}</pre>
          <div className="flex flex-wrap gap-2">
            <Button icon="mail" onClick={() => setConfirm(true)} disabled={!preview.smtp_ready}>
              발송
            </Button>
            <Button variant="secondary" onClick={() => setPreview(null)}>
              다시 수정
            </Button>
          </div>
          <ConfirmDialog
            open={confirm}
            title="이 메일을 보낼까요?"
            confirmLabel="보내기"
            loading={busy === "send"}
            onCancel={() => setConfirm(false)}
            onConfirm={() =>
              void run("send", async () => {
                const r = await mailSend(compose(), preview.content_hash);
                setConfirm(false);
                setSent(r.status === "SENT" ? `${r.to.length + r.cc.length}명에게 보냈습니다.` : `발송에 실패했습니다: ${r.error}`);
              }).then(() => setConfirm(false))
            }
          >
            <strong>{preview.to.length + preview.cc.length}명</strong>({[...preview.to, ...preview.cc].join(", ")})에게 &lsquo;{preview.subject}&rsquo;
            {preview.attachments.length > 0 && ` (첨부 ${preview.attachments.length}개)`}을(를) 보냅니다. 보낸 메일은 되돌릴 수 없습니다.
          </ConfirmDialog>
        </div>
      )}
    </Card>
  );
}

// ---- contacts --------------------------------------------------------------------------------------

function ContactForm({ initial, onSaved, onCancel }: { initial?: Contact; onSaved: () => void; onCancel?: () => void }) {
  const [v, setV] = useState({ name: initial?.name ?? "", email: initial?.email ?? "", organization: initial?.organization ?? "", memo: initial?.memo ?? "",
    project_id: initial?.project_id ?? "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = { ...v, project_id: v.project_id || null, organization: v.organization || null, memo: v.memo || null };
      await (initial ? updateContact(initial.id, body) : createContact(body));
      if (!initial) setV({ name: "", email: "", organization: "", memo: "", project_id: "" });
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="grid gap-2 md:grid-cols-[1fr_1.4fr_1fr_1fr_auto] md:items-end">
      <Field label="이름" required htmlFor={`c-name-${initial?.id ?? "new"}`}>
        <input id={`c-name-${initial?.id ?? "new"}`} className="field" maxLength={100} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />
      </Field>
      <Field label="이메일" required htmlFor={`c-email-${initial?.id ?? "new"}`}>
        <input id={`c-email-${initial?.id ?? "new"}`} className="field" type="email" maxLength={254} value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} />
      </Field>
      <Field label="소속" htmlFor={`c-org-${initial?.id ?? "new"}`}>
        <input id={`c-org-${initial?.id ?? "new"}`} className="field" maxLength={200} value={v.organization} onChange={(e) => setV({ ...v, organization: e.target.value })} />
      </Field>
      <Field label="담당 프로젝트" htmlFor={`c-project-${initial?.id ?? "new"}`}>
        <ProjectSelect id={`c-project-${initial?.id ?? "new"}`} value={v.project_id} onChange={(project_id) => setV({ ...v, project_id })} emptyLabel="없음" />
      </Field>
      <div className="flex gap-1.5">
        <Button type="submit" loading={busy} disabled={!v.name.trim() || !v.email.trim()}>
          {initial ? "저장" : "추가"}
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel}>
            취소
          </Button>
        )}
      </div>
      {error && <p className="text-xs text-red-600 md:col-span-5 dark:text-red-400">{error}</p>}
    </form>
  );
}

function Contacts() {
  const [q, setQ] = useState("");
  const { data, error, reload } = useAsync(() => listContacts({ q }), [q]);
  const [editing, setEditing] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Contact | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="space-y-4">
      <Card title="연락처 추가">
        <ContactForm onSaved={reload} />
      </Card>
      <Card title={`연락처${data ? ` (${data.length})` : ""}`}>
        <input className="field mb-3 md:w-64" placeholder="이름·이메일·소속 검색" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} aria-label="연락처 검색" />
        {error && <Alert title="연락처를 불러오지 못했습니다.">{error.message}</Alert>}
        {!data && !error && <Loading />}
        {data && !data.length && <EmptyState icon="mail" title="연락처가 없습니다." description="자주 보내는 사람을 등록해 두면 메일을 쓸 때 골라 넣을 수 있습니다." />}
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {data?.map((c) =>
            editing === c.id ? (
              <li key={c.id} className="py-3">
                <ContactForm initial={c} onSaved={() => (setEditing(null), reload())} onCancel={() => setEditing(null)} />
              </li>
            ) : (
              <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="font-medium">
                    {c.name} <span className="muted font-normal">{c.email}</span>
                  </p>
                  <p className="muted text-xs">
                    {[c.organization, c.project_name && `담당: ${c.project_name}`].filter(Boolean).join(" · ") || "-"}
                  </p>
                </div>
                <div className="flex gap-1">
                  <button type="button" className="rounded p-1.5 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800" onClick={() => setEditing(c.id)} aria-label={`${c.name} 수정`}>
                    <Icon name="edit" />
                  </button>
                  <button type="button" className="rounded p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-500/10" onClick={() => setRemoving(c)} aria-label={`${c.name} 삭제`}>
                    <Icon name="trash" />
                  </button>
                </div>
              </li>
            ),
          )}
        </ul>
      </Card>
      <ConfirmDialog
        open={!!removing}
        title="연락처를 삭제할까요?"
        tone="danger"
        confirmLabel="삭제"
        loading={busy}
        onCancel={() => setRemoving(null)}
        onConfirm={async () => {
          if (!removing) return;
          setBusy(true);
          try {
            await deleteContact(removing.id);
            setRemoving(null);
            reload();
          } finally {
            setBusy(false);
          }
        }}
      >
        &lsquo;{removing?.name}&rsquo;({removing?.email}) 연락처를 지웁니다. 이미 보낸 메일 기록에는 영향이 없습니다.
      </ConfirmDialog>
    </div>
  );
}

// ---- history ------------------------------------------------------------------------------------------

function History() {
  const [f, setF] = useState({ project: "", kind: "", status: "" });
  const { data, error } = useAsync(() => mailHistory({ ...f, project: f.project === "none" ? undefined : f.project }), [JSON.stringify(f)]);
  return (
    <Card>
      <div className="mb-3 flex flex-col gap-2 md:flex-row">
        <ProjectFilter value={f.project} onChange={(project) => setF({ ...f, project })} />
        <select className="field md:w-40" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} aria-label="종류">
          <option value="">모든 종류</option>
          <option value="MINUTES">회의록</option>
          <option value="REPORT">보고서</option>
          <option value="PROJECT_STATUS">진행 현황</option>
        </select>
        <select className="field md:w-32" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })} aria-label="결과">
          <option value="">모든 결과</option>
          <option value="SENT">발송됨</option>
          <option value="FAILED">실패</option>
        </select>
      </div>
      {error && <Alert title="발송 이력을 불러오지 못했습니다.">{error.message}</Alert>}
      {!data && !error && <Loading />}
      {data && !data.length && <EmptyState icon="mail" title="발송 이력이 없습니다." />}
      <ul className="divide-y divide-slate-200 dark:divide-slate-800">
        {data?.map((h) => (
          <li key={`${h.kind}-${h.id}`} className="py-2.5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{KIND_LABEL[h.kind]}</Badge>
              <span className="font-medium break-words">{h.subject}</span>
              {h.status === "SENT" ? (
                <Badge className="bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">발송됨</Badge>
              ) : (
                <Badge className="bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300">실패</Badge>
              )}
            </div>
            <p className="muted mt-0.5 text-xs break-words">
              {formatDateTime(h.sent_at)}
              {h.sent_by && ` · ${h.sent_by}`} · {[...h.to, ...h.cc].join(", ")}
              {h.attachments.length > 0 && ` · 첨부 ${h.attachments.join(", ")}`}
              {h.project_name && ` · ${h.project_name}`}
              {h.meeting_id && (
                <>
                  {" · "}
                  <Link href={`/meetings/${h.meeting_id}`} className="hover:text-indigo-600">
                    {h.source_title}
                  </Link>
                </>
              )}
              {h.report_id && (
                <>
                  {" · "}
                  <Link href={`/reports/${h.report_id}`} className="hover:text-indigo-600">
                    {h.source_title}
                  </Link>
                </>
              )}
            </p>
            {h.error && <p className="mt-0.5 text-xs text-red-600 dark:text-red-400">{h.error}</p>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function EmailsView() {
  const params = useSearchParams();
  const report = params.get("report");
  const project = params.get("project");
  const initialTab = params.get("tab");
  const [tab, setTab] = useState<Tab>(initialTab === "contacts" || initialTab === "history" ? initialTab : "compose");
  return (
    <>
      <PageHeader title="메일" description="보고서·프로젝트 현황 메일을 쓰고, 미리보기로 확인한 뒤 직접 승인해야 보냅니다. AI는 메일을 보내지 않습니다." />
      <div className="mb-4">
        <Tabs<Tab>
          tabs={[
            { id: "compose", label: "새 메일" },
            { id: "contacts", label: "연락처" },
            { id: "history", label: "발송 이력" },
          ]}
          value={tab}
          onChange={setTab}
        />
      </div>
      {tab === "compose" && <Compose initialReport={report && ID.test(report) ? report : null} initialProject={project && ID.test(project) ? project : null} />}
      {tab === "contacts" && <Contacts />}
      {tab === "history" && <History />}
    </>
  );
}

export default function EmailsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <EmailsView />
    </Suspense>
  );
}
