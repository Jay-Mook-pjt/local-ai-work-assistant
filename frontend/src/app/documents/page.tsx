"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useDeferredValue, useState } from "react";
import { Alert, Button, Card, Field, Loading, PageHeader } from "@/components/common/ui";
import { DocumentDetailDialog, UploadDocumentDialog } from "@/components/knowledge/DocumentDialogs";
import { DocumentTable, SearchPanel } from "@/components/knowledge/KnowledgeViews";
import { ProjectFilter } from "@/components/project/ProjectFilter";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { useAsync } from "@/hooks/useAsync";
import { CATEGORIES, CATEGORY_LABEL, FILE_TYPE_LABEL, TEXT_STATUS_LABEL } from "@/lib/knowledge";
import { listDocuments } from "@/services/knowledge";
import { FILE_TYPES, TEXT_STATUSES, type KnowledgeDocument } from "@/types/knowledge";

const ID = /^[0-9a-f]{32}$/;

function DocumentsView() {
  const params = useSearchParams();
  const initial = params.get("project") ?? "";
  const [searchProject, setSearchProject] = useState(ID.test(initial) ? initial : "");
  const [filter, setFilter] = useState({ project: ID.test(initial) ? initial : "", status: "", file_type: "", q: "", category: "", verified: "" });
  const q = useDeferredValue(filter.q);
  const [uploading, setUploading] = useState(false);
  // ?doc=&chunk= (e.g. from an assistant citation) opens that document at its passage.
  const linkDoc = params.get("doc");
  const linkChunk = params.get("chunk");
  const [open, setOpen] = useState<{ id: string; chunk?: string } | null>(
    linkDoc && ID.test(linkDoc) ? { id: linkDoc, chunk: linkChunk && ID.test(linkChunk) ? linkChunk : undefined } : null,
  );
  const { data, error, loading, setData, reload } = useAsync(() => listDocuments({ ...filter, q }), [JSON.stringify({ ...filter, q })], {
    pollMs: 2000,
    shouldPoll: (d) => !!d?.some((x) => x.text_status === "PENDING"),
  });
  const replace = (d: KnowledgeDocument) => {
    if (data) setData(data.map((x) => (x.id === d.id ? { ...x, ...d } : x)));
    if (d.text_status === "PENDING") reload(); // restart polling until indexing finishes
  };

  return (
    <>
      <PageHeader
        title="문서"
        description="업무 문서를 프로젝트별로 등록하고, 문서와 회의 기록에서 근거와 함께 찾습니다. 모든 파일과 색인은 이 Mac 안에만 있습니다."
        actions={
          <Button icon="upload" onClick={() => setUploading(true)}>
            문서 등록
          </Button>
        }
      />
      <div className="space-y-5">
        <Card title="검색">
          <div className="space-y-4">
            <Field label="검색할 프로젝트" required htmlFor="search-project" hint="다른 프로젝트의 문서와 회의는 결과에 나오지 않습니다.">
              <ProjectSelect id="search-project" value={searchProject} onChange={setSearchProject} emptyLabel="프로젝트 선택" />
            </Field>
            {searchProject ? (
              <SearchPanel key={searchProject} projectId={searchProject} onOpenDocument={(id, chunk) => setOpen({ id, chunk })} />
            ) : (
              <p className="muted text-sm">프로젝트를 먼저 고르세요.</p>
            )}
          </div>
        </Card>
        <Card title={`등록된 문서${data ? ` (${data.length})` : ""}`}>
          <div className="mb-3 flex flex-col gap-2 md:flex-row md:flex-wrap">
            <ProjectFilter value={filter.project} onChange={(project) => setFilter((f) => ({ ...f, project }))} />
            <select className="field md:w-36" value={filter.status} onChange={(e) => setFilter((f) => ({ ...f, status: e.target.value }))} aria-label="색인 상태">
              <option value="">모든 상태</option>
              {TEXT_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {TEXT_STATUS_LABEL[s]}
                </option>
              ))}
            </select>
            <select className="field md:w-36" value={filter.file_type} onChange={(e) => setFilter((f) => ({ ...f, file_type: e.target.value }))} aria-label="형식">
              <option value="">모든 형식</option>
              {FILE_TYPES.map((t) => (
                <option key={t} value={t}>
                  {FILE_TYPE_LABEL[t]}
                </option>
              ))}
            </select>
            <select className="field md:w-40" value={filter.category} onChange={(e) => setFilter((f) => ({ ...f, category: e.target.value }))} aria-label="문서 종류">
              <option value="">모든 종류</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_LABEL[c]}
                </option>
              ))}
              <option value="none">종류 없음</option>
            </select>
            <select className="field md:w-36" value={filter.verified} onChange={(e) => setFilter((f) => ({ ...f, verified: e.target.value }))} aria-label="검증 여부">
              <option value="">검증 전체</option>
              <option value="true">검증된 지식</option>
              <option value="false">검증 전</option>
            </select>
            <input className="field md:w-56" placeholder="제목·파일 이름" value={filter.q} maxLength={200} onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))} aria-label="제목 검색" />
          </div>
          {error && <Alert title="문서 목록을 불러오지 못했습니다.">{error.message}</Alert>}
          {loading && !data && <Loading />}
          {data && (
            <DocumentTable
              docs={data}
              showProject
              onOpen={(id) => setOpen({ id })}
              onChanged={replace}
              onRemoved={(id) => setData(data.filter((x) => x.id !== id))}
            />
          )}
        </Card>
      </div>
      <UploadDocumentDialog
        open={uploading}
        onClose={() => setUploading(false)}
        onUploaded={() => {
          setUploading(false);
          reload();
        }}
      />
      <DocumentDetailDialog id={open?.id ?? null} focusChunk={open?.chunk} onClose={() => setOpen(null)} onChanged={() => reload()} />
    </>
  );
}

export default function DocumentsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <DocumentsView />
    </Suspense>
  );
}
