"use client";

// Role-based workspace PHASE 6 — development support. Five tools answered by the local AI (qwen3:14b) with the project's
// technical environment, an optional work item and the project's documents / defects as cited records. Code and analyses are
// suggestions only: nothing is run, nothing is written to a repository, setting or record. POST /api/dev/assist.

import { useEffect, useRef, useState } from "react";
import { useCurrentProject } from "@/components/layout/ProjectContext";
import { ProjectSelect } from "@/components/project/ProjectPicker";
import { Badge, Button, Callout, EmptyState, FormField, NativeSelect, PageHeader, Panel, Spinner, Tabs, Textarea } from "@/components/ui";
import { AiAnswer } from "@/components/workspace/AiAnswer";
import { TechEnvPanel } from "@/components/workspace/TechEnvPanel";
import { useAnswerEvents } from "@/hooks/useAnswerEvents";
import { useAsync } from "@/hooks/useAsync";
import { DEV_MODES, MATERIAL_MAX, REQUEST_MAX, devError } from "@/lib/dev";
import { formatDateTime } from "@/lib/format";
import { getChatSession } from "@/services/chat";
import { askDev, devHistory } from "@/services/dev";
import { getMyWork } from "@/services/workspace";
import type { DevMode } from "@/types/dev";

function Result({ sessionId, onDone }: { sessionId: string; onDone: () => void }) {
  const liveRef = useRef(false); // PHASE 3: stage changes arrive over the event stream; polling is the fallback
  const s = useAsync(() => getChatSession(sessionId), [sessionId], {
    pollMs: 1500,
    shouldPoll: (d) => !liveRef.current && !!d?.messages.some((m) => m.status === "PENDING"),
  });
  useAnswerEvents(sessionId, s.data, s.setData, s.reload, liveRef);
  const answer = s.data?.messages.find((m) => m.role === "assistant");
  const question = s.data?.messages.find((m) => m.role === "user");
  const status = answer?.status;
  useEffect(() => {
    if (status && status !== "PENDING") onDone();
  }, [status, onDone]);
  if (s.error) return <Callout tone="danger">{s.error.message}</Callout>;
  if (!s.data) return <Spinner className="size-4" />;
  return (
    <Panel title={s.data.title} meta={<Badge tone="ai">AI 개발 지원</Badge>} bodyClassName="space-y-3 p-4">
      {question && (
        <details className="rounded-sm border border-border px-3 py-2 text-small">
          <summary className="cursor-pointer text-muted-foreground">보낸 요청 보기</summary>
          <pre className="mt-2 max-h-64 overflow-auto font-mono text-caption break-words whitespace-pre-wrap">{question.content}</pre>
        </details>
      )}
      {answer ? (
        <AiAnswer
          m={answer}
          onChanged={s.reload}
          pendingText="기술 환경 · 문서 · 결함을 찾고 이 Mac의 로컬 AI가 답을 만듭니다(보통 수십 초). 화면을 떠나도 계속 만들어집니다."
        />
      ) : null}
    </Panel>
  );
}

export default function DevPage() {
  const { current } = useCurrentProject();
  const [picked, setPicked] = useState("");
  const projectId = current?.id ?? picked;
  const [mode, setMode] = useState<DevMode>("CODE_DRAFT");
  const [request, setRequest] = useState("");
  const [material, setMaterial] = useState("");
  const [work, setWork] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const items = useAsync(() => (projectId ? getMyWork(projectId) : Promise.resolve(null)), [projectId]);
  const history = useAsync(() => (projectId ? devHistory(projectId) : Promise.resolve([])), [projectId]);
  const m = DEV_MODES.find((x) => x.id === mode)!;

  const submit = async () => {
    const err = devError(mode, request, material, !!work);
    setError(err);
    setNotice(null);
    if (err || !projectId) return;
    const [work_kind, work_id] = work ? work.split(":") : [null, null];
    setBusy(true);
    try {
      const r = await askDev({
        project_id: projectId,
        mode,
        request: request.trim(),
        material,
        work_kind,
        work_id,
      });
      setSessionId(r.session_id);
      if (r.masked) setNotice(`비밀번호·키로 보이는 값 ${r.masked}개를 가리고 저장했습니다.`);
      history.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="개발 지원" description="코드 초안 · 코드 검토 · 오류 로그 분석 · 테스트 케이스를 이 Mac의 로컬 AI가 제안합니다. 코드를 실행하거나 저장소 · 설정 · 기록을 바꾸지 않습니다." />
      {!current && (
        <Panel className="mb-5" bodyClassName="p-4">
          <FormField id="dev-project" label="프로젝트" hint="사이드바에서 프로젝트를 고르면 자동으로 정해집니다.">
            <ProjectSelect id="dev-project" value={picked} onChange={setPicked} emptyLabel="프로젝트 선택" />
          </FormField>
        </Panel>
      )}
      {!projectId ? (
        <EmptyState title="프로젝트를 고르세요" description="AI는 고른 프로젝트의 기술 환경 · 문서 · 결함만 참고합니다." />
      ) : (
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22.5rem]">
          <div className="min-w-0 space-y-4">
            <Panel bodyClassName="space-y-3 p-4">
              <Tabs<DevMode> variant="segmented" label="도구" value={mode} onChange={(x) => (setMode(x), setError(null))} tabs={DEV_MODES.map((x) => ({ id: x.id, label: x.label }))} className="flex-wrap" />
              <p className="text-small text-muted-foreground">{m.hint}</p>
              <FormField id="dev-request" label="요청">
                <Textarea id="dev-request" rows={2} maxLength={REQUEST_MAX} value={request} onChange={(e) => setRequest(e.target.value)} placeholder={m.placeholder} />
              </FormField>
              {m.material !== "none" && (
                <FormField id="dev-material" label={m.materialLabel} hint={`${material.length.toLocaleString()} / ${MATERIAL_MAX.toLocaleString()}자 · 비밀번호 · 키는 붙여 넣지 마세요(보이는 값은 자동으로 가립니다).`}>
                  <Textarea id="dev-material" rows={8} maxLength={MATERIAL_MAX} value={material} onChange={(e) => setMaterial(e.target.value)} className="font-mono text-small" spellCheck={false} />
                </FormField>
              )}
              <FormField id="dev-work" label="연결할 내 업무 (선택)" hint="연결하면 그 업무와 확정된 연결 자료(요구사항 · 회의 · 문서)를 함께 참고합니다.">
                <NativeSelect id="dev-work" value={work} onChange={(e) => setWork(e.target.value)} className="w-full">
                  <option value="">연결 안 함</option>
                  {items.data?.items.map((i) => (
                    <option key={`${i.kind}:${i.id}`} value={`${i.kind}:${i.id}`}>
                      [{i.kind === "TASK" ? "회의 업무" : i.kind === "DEFECT" ? "결함" : i.kind === "TEST" ? "테스트" : "WBS"}] {i.title}
                    </option>
                  ))}
                </NativeSelect>
              </FormField>
              {error && <Callout tone="danger">{error}</Callout>}
              {notice && <Callout tone="warning">{notice}</Callout>}
              <div className="flex justify-end">
                <Button variant="primary" loading={busy} onClick={() => void submit()}>
                  {mode === "SIMILAR" ? "비슷한 기록 찾기" : "AI에게 요청"}
                </Button>
              </div>
            </Panel>
            {sessionId && <Result key={sessionId} sessionId={sessionId} onDone={history.reload} />}
          </div>
          <aside className="min-w-0 space-y-4 lg:sticky lg:top-16">
            <TechEnvPanel projectId={projectId} />
            <Panel title="최근 요청" bodyClassName="p-0">
              {history.data?.length ? (
                <ul className="divide-y divide-border">
                  {history.data.slice(0, 12).map((h) => (
                    <li key={h.session_id}>
                      <button type="button" onClick={() => setSessionId(h.session_id)} className="flex w-full min-w-0 flex-col items-start gap-0.5 px-4 py-2 text-left hover:bg-surface-muted">
                        <span className="w-full truncate text-small">{h.title}</span>
                        <span className="text-caption text-muted-foreground">
                          {formatDateTime(h.created_at)}
                          {h.status === "PENDING" ? " · 답변 중" : h.status === "FAILED" ? " · 실패" : ""}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="px-4 py-3 text-small text-muted-foreground">아직 요청이 없습니다.</p>
              )}
            </Panel>
          </aside>
        </div>
      )}
    </>
  );
}
