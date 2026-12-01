"use client";

import { useState } from "react";
import { Alert, Badge, Button, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { ORIGIN_LABEL, relationOptions } from "@/lib/req";
import { createLink, deleteLink, linksOf, traceObjects, traceRules } from "@/services/req";
import type { ObjType } from "@/types/req";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Traceability links of one object (stored + derived), with a small form to add one. The full graph view is SI-G. */
export function LinkPanel({ projectId, type, id, canCreate, onChanged }: { projectId: string; type: ObjType; id: string; canCreate: boolean; onChanged?: () => void }) {
  const [tick, setTick] = useState(0);
  const links = useAsync(() => linksOf(projectId, type, id), [projectId, type, id, tick]);
  const rules = useAsync(() => traceRules(), []);
  const [rel, setRel] = useState("");
  const [ttype, setTtype] = useState<ObjType | "">("");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const options = rules.data ? relationOptions(rules.data, type) : [];
  const targets = options.find((o) => o.relation === rel)?.targets ?? [];
  const objs = useAsync(() => (ttype ? traceObjects(projectId, ttype) : Promise.resolve([])), [projectId, ttype]);
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setTick((n) => n + 1);
      onChanged?.();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-2">
      {error && <Alert>{error}</Alert>}
      {links.data && links.data.links.length === 0 && <p className="muted text-xs">연결이 없습니다.</p>}
      <ul className="space-y-1 text-xs">
        {links.data?.links.map((l, i) => (
          <li key={l.id ?? `d${i}`} className="flex flex-wrap items-center gap-1.5">
            <Badge className="bg-surface-muted text-foreground-secondary">
              {l.direction === "out" ? "→" : "←"} {l.relation_label}
            </Badge>
            <span className="muted">{l.other.type_label}</span>
            <span className="min-w-0 flex-1 truncate">{l.other.label}</span>
            <span className={cx("text-caption", l.approval_status === "PROPOSED" ? "text-warning-text" : "muted")}>
              {l.approval_status === "PROPOSED" ? "제안" : ORIGIN_LABEL[l.origin]}
            </span>
            {l.editable && l.id && (
              <button type="button" className="muted hover:text-danger-text" aria-label={`${l.other.label} 연결 삭제`} disabled={busy} onClick={() => void act(() => deleteLink(l.id!))}>
                ✕
              </button>
            )}
          </li>
        ))}
      </ul>
      {canCreate && options.length > 0 && (
        <div className="flex flex-wrap items-end gap-1.5">
          <select className="field w-28 py-1 text-xs" aria-label="관계" value={rel} onChange={(e) => (setRel(e.target.value), setTtype(""), setTarget(""))}>
            <option value="">관계</option>
            {options.map((o) => (
              <option key={o.relation} value={o.relation}>
                {o.label}
              </option>
            ))}
          </select>
          <select className="field w-28 py-1 text-xs" aria-label="대상 유형" value={ttype} disabled={!rel} onChange={(e) => (setTtype(e.target.value as ObjType), setTarget(""))}>
            <option value="">대상 유형</option>
            {targets.map((t) => (
              <option key={t} value={t}>
                {rules.data?.types.find((x) => x.type === t)?.label ?? t}
              </option>
            ))}
          </select>
          <select className="field min-w-40 flex-1 py-1 text-xs" aria-label="대상" value={target} disabled={!ttype} onChange={(e) => setTarget(e.target.value)}>
            <option value="">대상 선택</option>
            {objs.data
              ?.filter((o) => !(o.type === type && o.id === id))
              .map((o) => (
                <option key={o.id} value={o.id}>
                  {o.label}
                </option>
              ))}
          </select>
          <Button
            variant="secondary"
            className="px-2 py-1 text-xs"
            disabled={!target || busy}
            onClick={() =>
              void act(() => createLink(projectId, { source_type: type, source_id: id, relation_type: rel, target_type: ttype as ObjType, target_id: target })).then(
                (ok) => ok && setTarget(""),
              )
            }
          >
            연결
          </Button>
        </div>
      )}
    </div>
  );
}
