"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Loading, PageHeader } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { addSection, moveSection, nextCustomKey, templateProblems } from "@/lib/reportTemplate";
import { clearTemplateForm, createTemplate, getTemplate, listTemplates, reportKinds, templateFormUrl, updateTemplate, uploadTemplateForm } from "@/services/reports";
import type { ReportKind, ReportKindInfo, ReportTemplate, TemplateSection } from "@/types/report";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

function SectionsEditor({ kind, sections, onChange, disabled }: { kind: ReportKindInfo; sections: TemplateSection[]; onChange: (s: TemplateSection[]) => void; disabled: boolean }) {
  const keys = kind.section_keys ?? [];
  const unused = keys.filter((k) => !sections.some((s) => s.key === k.key));
  const set = (i: number, patch: Partial<TemplateSection>) => onChange(sections.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  return (
    <div className="space-y-2">
      {sections.map((s, i) => {
        const builtin = keys.find((k) => k.key === s.key);
        return (
          <div key={s.key} className="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
            <div className="flex flex-wrap items-center gap-2">
              <span className="muted w-24 shrink-0 text-xs">{builtin ? `기본: ${builtin.title}` : "추가 섹션"}</span>
              <input className="field min-w-40 flex-1 py-1 text-sm" maxLength={100} aria-label="섹션 제목" value={s.title} disabled={disabled} onChange={(e) => set(i, { title: e.target.value })} />
              <Button variant="ghost" className="px-1.5 py-0.5 text-xs" disabled={disabled || i === 0} onClick={() => onChange(moveSection(sections, i, -1))} aria-label="위로">
                ↑
              </Button>
              <Button variant="ghost" className="px-1.5 py-0.5 text-xs" disabled={disabled || i === sections.length - 1} onClick={() => onChange(moveSection(sections, i, 1))} aria-label="아래로">
                ↓
              </Button>
              <Button variant="ghost" className="px-1.5 py-0.5 text-xs text-red-600" disabled={disabled || sections.length === 1} onClick={() => onChange(sections.filter((_, j) => j !== i))}>
                빼기
              </Button>
            </div>
            <input
              className="field mt-1.5 py-1 text-xs"
              maxLength={300}
              aria-label="작성 지침"
              placeholder={builtin ? "작성 지침 (선택) — 예: 고객 관점에서 세 줄 이내로" : "작성 지침 (필수) — 이 섹션에 무엇을 쓸지"}
              value={s.guide ?? ""}
              disabled={disabled}
              onChange={(e) => set(i, { guide: e.target.value || null })}
            />
          </div>
        );
      })}
      {!disabled && (
        <div className="flex flex-wrap gap-1.5">
          {unused.map((k) => (
            <Button key={k.key} variant="secondary" className="px-2 py-0.5 text-xs" onClick={() => onChange(addSection(sections, k.key, k.title))}>
              + {k.title}
            </Button>
          ))}
          <Button variant="secondary" className="px-2 py-0.5 text-xs" disabled={sections.length >= 15} onClick={() => onChange(addSection(sections, nextCustomKey(sections), "새 섹션"))}>
            + 추가 섹션
          </Button>
        </div>
      )}
    </div>
  );
}

function TemplateDialog({ kinds, initial, onClose, onSaved }: { kinds: ReportKindInfo[]; initial: ReportTemplate | null; onClose: () => void; onSaved: () => void }) {
  const [t, setT] = useState<ReportTemplate | null>(initial);
  const [kind, setKind] = useState<ReportKind>(initial?.kind ?? "WEEKLY");
  const [name, setName] = useState(initial?.name ?? "");
  const [project, setProject] = useState(initial?.project_id ?? "");
  const info = kinds.find((k) => k.kind === kind);
  const fresh = (k: ReportKindInfo | undefined): TemplateSection[] => (k?.section_keys ?? []).map((s) => ({ key: s.key, title: s.title, guide: null }));
  const [sections, setSections] = useState<TemplateSection[]>(initial?.sections ?? fresh(info));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const canEdit = !t || t.can?.manage !== false;
  const act = async (fn: () => Promise<ReportTemplate | void>, msg: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await fn();
      if (r) setT(r);
      onSaved();
      setNotice(msg);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const problems = templateProblems(name, sections);
  const save = () => {
    if (problems.length) return setError(problems[0]);
    void act(
      () => (t ? updateTemplate(t.id, { name: name.trim(), sections }) : createTemplate({ kind, name: name.trim(), project_id: project || null, sections })),
      t ? "저장했습니다." : "템플릿을 만들었습니다. DOCX 양식을 올릴 수 있습니다.",
    );
  };
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={t ? `템플릿 · ${t.name}` : "새 보고서 템플릿"}
      footer={
        <>
          {t && canEdit && (
            <Button variant="ghost" className="mr-auto" disabled={busy} onClick={() => void act(() => updateTemplate(t.id, { active: !t.active }), t.active ? "사용 중지했습니다." : "다시 사용합니다.")}>
              {t.active ? "사용 중지" : "다시 사용"}
            </Button>
          )}
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            닫기
          </Button>
          {canEdit && (
            <Button onClick={save} loading={busy}>
              {t ? "저장" : "만들기"}
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-4">
        {error && <Alert>{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-xs">
            <span className="muted mb-1 block">보고서 종류</span>
            <select
              className="field py-1.5 text-sm"
              value={kind}
              disabled={!!t}
              onChange={(e) => {
                const k = e.target.value as ReportKind;
                setKind(k);
                setSections(fresh(kinds.find((x) => x.kind === k)));
              }}
            >
              {kinds.map((k) => (
                <option key={k.kind} value={k.kind}>
                  {k.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">템플릿 이름</span>
            <input className="field py-1.5 text-sm" maxLength={200} value={name} disabled={!canEdit} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">적용 범위</span>
            {t ? (
              <span className="block py-1.5 text-sm">{t.project_id ? "프로젝트 템플릿" : "공통 템플릿"}</span>
            ) : (
              <ProjectSelect id="tpl-project" value={project} onChange={setProject} emptyLabel="공통 (관리자)" />
            )}
          </label>
        </div>
        {info && (
          <div className="space-y-1.5">
            <h4 className="text-sm font-semibold">섹션</h4>
            <p className="muted text-xs">기본 섹션을 고르고 순서·제목을 바꾸거나, 작성 지침을 적은 추가 섹션을 넣을 수 있습니다. AI는 이 섹션만 씁니다. 표와 수치는 템플릿과 관계없이 기록에서 그대로 만듭니다.</p>
            <SectionsEditor kind={info} sections={sections} onChange={setSections} disabled={!canEdit} />
          </div>
        )}
        {t && (
          <div className="space-y-1.5 border-t border-slate-100 pt-3 dark:border-slate-800">
            <h4 className="text-sm font-semibold">DOCX 양식</h4>
            <p className="muted text-xs">회사 양식(.docx, 5MB 이하, 매크로 없음)을 올리면 DOCX로 내보낼 때 양식의 머리글·바닥글·글꼴을 유지하고 본문을 보고서 내용으로 채웁니다. PDF는 기본 형식 그대로입니다.</p>
            {t.docx_filename ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <a href={templateFormUrl(t.id)} className="text-indigo-600 hover:underline dark:text-indigo-400">
                  {t.docx_filename}
                </a>
                <span className="muted text-xs">{Math.round((t.docx_size ?? 0) / 1024)}KB</span>
                {canEdit && (
                  <Button variant="ghost" className="px-2 py-0.5 text-xs" disabled={busy} onClick={() => void act(() => clearTemplateForm(t.id), "양식을 쓰지 않습니다(파일은 보관됨).")}>
                    양식 쓰지 않기
                  </Button>
                )}
              </div>
            ) : (
              <p className="muted text-xs">올린 양식이 없습니다.</p>
            )}
            {canEdit && (
              <div className="flex flex-wrap items-center gap-2">
                <input ref={fileRef} type="file" accept=".docx" className="text-xs" aria-label="DOCX 양식 파일" />
                <Button
                  variant="secondary"
                  className="px-2.5 py-1 text-xs"
                  disabled={busy}
                  onClick={() => {
                    const f = fileRef.current?.files?.[0];
                    if (!f) return setError("올릴 .docx 파일을 고르세요.");
                    void act(async () => {
                      const r = await uploadTemplateForm(t.id, f);
                      if (fileRef.current) fileRef.current.value = "";
                      return r;
                    }, "양식을 올렸습니다.");
                  }}
                >
                  양식 올리기
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

export default function ReportTemplatesPage() {
  const kinds = useAsync(() => reportKinds(), []);
  const [project, setProject] = useState("");
  const [showOff, setShowOff] = useState(false);
  const list = useAsync(() => listTemplates({ project_id: project || undefined, include_inactive: showOff }), [project, showOff]);
  const [open, setOpen] = useState<{ t: ReportTemplate | null } | null>(null);
  const rows = (list.data ?? []).filter((t) => !t.builtin);
  return (
    <>
      <PageHeader
        title="보고서 템플릿"
        description="보고서 종류별로 섹션 구성과 DOCX 양식을 정합니다. 공통 템플릿은 관리자가, 프로젝트 템플릿은 그 프로젝트의 PM·PL이 관리합니다."
        actions={
          <>
            <Link href="/reports" className="text-sm text-indigo-600 hover:underline dark:text-indigo-400">
              ← 보고서
            </Link>
            <Button icon="plus" onClick={() => setOpen({ t: null })} disabled={!kinds.data}>
              새 템플릿
            </Button>
          </>
        }
      />
      <Card>
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <div className="w-64">
            <ProjectSelect id="tpl-filter" value={project} onChange={setProject} emptyLabel="공통 템플릿만" />
          </div>
          <label className="flex items-center gap-1.5 text-sm">
            <input type="checkbox" checked={showOff} onChange={(e) => setShowOff(e.target.checked)} /> 사용 중지 포함
          </label>
        </div>
        {list.error && <Alert>{list.error.message}</Alert>}
        {list.loading && !list.data && <Loading />}
        {list.data && rows.length === 0 && <EmptyState icon="report" title="만든 템플릿이 없습니다" description="템플릿이 없으면 보고서 종류의 기본 구성을 씁니다." />}
        {rows.length > 0 && (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {rows.map((t) => (
              <li key={t.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                <button
                  type="button"
                  className="min-w-0 flex-1 text-left hover:text-indigo-600 dark:hover:text-indigo-400"
                  onClick={() => void getTemplate(t.id).then((full) => setOpen({ t: full }))}
                >
                  <b>{t.name}</b> <span className="muted text-xs">· {t.kind_label} · 섹션 {t.sections.length}개</span>
                </button>
                <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{t.project_id ? "프로젝트" : "공통"}</Badge>
                {t.docx_filename && <Badge className="bg-indigo-100 text-indigo-800 dark:bg-indigo-500/15 dark:text-indigo-300">DOCX 양식</Badge>}
                {!t.active && <Badge className="bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400">사용 중지</Badge>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {open && kinds.data && <TemplateDialog kinds={kinds.data} initial={open.t} onClose={() => setOpen(null)} onSaved={list.reload} />}
    </>
  );
}
