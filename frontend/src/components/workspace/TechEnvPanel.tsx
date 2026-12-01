"use client";

// Role-based workspace PHASE 6 — the project's technical environment. Everyone in the project reads it; PM / PL edit it.
// The AI is always given it (development support, the work item AI panel).

import { useState } from "react";
import { Badge, Button, Callout, Dialog, FormField, Input, Panel, Spinner, Textarea } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { parseList } from "@/lib/dev";
import { formatDateTime } from "@/lib/format";
import { getTechEnv, putTechEnv } from "@/services/dev";
import type { TechEnv, TechEnvFields } from "@/types/dev";

const SHORT: (keyof TechEnvFields)[] = ["language", "version", "framework", "runtime", "database", "os", "platform", "network"];

function Editor({ env, onClose, onSaved }: { env: TechEnv; onClose: () => void; onSaved: (e: TechEnv) => void }) {
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries([...SHORT, "conventions"].map((k) => [k, env[k as keyof TechEnvFields] ?? ""])));
  const [libs, setLibs] = useState(env.approved_libraries.join("\n"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onSaved(await putTechEnv(env.project_id, { ...v, approved_libraries: parseList(libs) }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open
      size="lg"
      onClose={onClose}
      title="기술 환경 편집"
      description="AI가 코드 초안·검토·분석에 참고합니다. 비워 둔 항목은 AI에 전달하지 않습니다."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            취소
          </Button>
          <Button variant="primary" loading={busy} onClick={() => void save()}>
            저장
          </Button>
        </>
      }
    >
      <div className="grid gap-3 sm:grid-cols-2">
        {SHORT.map((k) => (
          <FormField key={k} id={`te-${k}`} label={env.labels[k]}>
            <Input id={`te-${k}`} maxLength={k === "framework" || k === "platform" || k === "network" ? 200 : 100} value={v[k]} onChange={(e) => setV((x) => ({ ...x, [k]: e.target.value }))} />
          </FormField>
        ))}
        <FormField id="te-conventions" label={env.labels.conventions} className="sm:col-span-2">
          <Textarea id="te-conventions" rows={4} maxLength={4000} value={v.conventions} onChange={(e) => setV((x) => ({ ...x, conventions: e.target.value }))} />
        </FormField>
        <FormField id="te-libs" label="허용 라이브러리" hint="한 줄에 하나(또는 쉼표). 목록에 없는 라이브러리는 AI가 '도입 승인 필요'로 표시합니다." className="sm:col-span-2">
          <Textarea id="te-libs" rows={4} value={libs} onChange={(e) => setLibs(e.target.value)} />
        </FormField>
      </div>
      {error && <Callout tone="danger" className="mt-3">{error}</Callout>}
    </Dialog>
  );
}

export function TechEnvPanel({ projectId }: { projectId: string }) {
  const env = useAsync(() => getTechEnv(projectId), [projectId]);
  const [editing, setEditing] = useState(false);
  const e = env.data;
  return (
    <Panel
      title="기술 환경"
      actions={e?.can_edit ? (
        <Button variant="secondary" size="sm" onClick={() => setEditing(true)}>
          편집
        </Button>
      ) : undefined}
      bodyClassName="space-y-2 p-4"
    >
      {env.error ? (
        <Callout tone="danger">{env.error.message}</Callout>
      ) : !e ? (
        <Spinner className="size-4" />
      ) : e.empty ? (
        <p className="text-small text-muted-foreground">
          등록된 기술 환경이 없습니다. {e.can_edit ? "편집에서 언어·프레임워크·DB·코딩 규칙을 적으면 AI 답변이 프로젝트에 맞춰집니다." : "PM · PL이 등록할 수 있습니다."}
        </p>
      ) : (
        <>
          <dl className="grid grid-cols-[6.5rem_1fr] gap-x-3 gap-y-1.5 text-small">
            {SHORT.filter((k) => e[k]).map((k) => (
              <div key={k} className="contents">
                <dt className="text-muted-foreground">{e.labels[k]}</dt>
                <dd className="min-w-0 break-words">{e[k]}</dd>
              </div>
            ))}
          </dl>
          {e.approved_libraries.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {e.approved_libraries.map((l) => (
                <Badge key={l} tone="outline">
                  {l}
                </Badge>
              ))}
            </div>
          )}
          {e.conventions && <p className="text-small break-words whitespace-pre-wrap text-foreground-secondary">{e.conventions}</p>}
          {e.updated_at && (
            <p className="text-caption text-muted-foreground">
              {e.updated_by} · {formatDateTime(e.updated_at)}
            </p>
          )}
        </>
      )}
      {editing && e && (
        <Editor
          env={e}
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            env.setData(saved);
            setEditing(false);
          }}
        />
      )}
    </Panel>
  );
}
