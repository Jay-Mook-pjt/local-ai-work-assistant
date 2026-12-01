"use client";

// Role-based workspace PHASE 6 — kind of a knowledge document and "verified knowledge". The kind is set by anyone who may
// upload; verification is a PM / PL decision, never the uploader's and never the AI's (the backend checks both).

import { BadgeCheck } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Callout, NativeSelect } from "@/components/ui";
import { formatDateTime } from "@/lib/format";
import { CATEGORIES, CATEGORY_LABEL } from "@/lib/knowledge";
import { updateDocument, verifyDocument } from "@/services/knowledge";
import type { KnowledgeCategory, KnowledgeDocument } from "@/types/knowledge";

export function KnowledgeBadges({ d }: { d: KnowledgeDocument }) {
  if (!d.category && !d.verified_at) return null;
  return (
    <span className="ml-1.5 inline-flex flex-wrap gap-1 align-middle">
      {d.category && <Badge tone="outline">{CATEGORY_LABEL[d.category]}</Badge>}
      {d.verified_at && (
        <Badge tone="success" icon={<BadgeCheck />}>
          검증된 지식
        </Badge>
      )}
    </span>
  );
}

export function KnowledgeClassSection({ d, onChanged }: { d: KnowledgeDocument; onChanged: (d: KnowledgeDocument) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<KnowledgeDocument>) => {
    setBusy(true);
    setError(null);
    try {
      onChanged(await fn());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="space-y-2 rounded-md border border-border p-3">
      <h4 className="text-small font-semibold">지식 분류</h4>
      <div className="flex flex-wrap items-center gap-2">
        <NativeSelect
          aria-label="문서 종류"
          className="w-44"
          value={d.category ?? ""}
          disabled={busy}
          onChange={(e) => void run(() => updateDocument(d.id, { category: (e.target.value || null) as KnowledgeCategory | null }))}
        >
          <option value="">종류 없음</option>
          {CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {CATEGORY_LABEL[c]}
            </option>
          ))}
        </NativeSelect>
        {d.verified_at ? (
          <Badge tone="success" icon={<BadgeCheck />}>
            검증된 지식 · {d.verified_by} · {formatDateTime(d.verified_at)}
          </Badge>
        ) : (
          <span className="text-small text-muted-foreground">검증 전</span>
        )}
        {d.can_verify && (
          <Button variant={d.verified_at ? "secondary" : "primary"} size="sm" loading={busy} onClick={() => void run(() => verifyDocument(d.id, !d.verified_at))}>
            {d.verified_at ? "검증 취소" : "검증된 지식으로 확정"}
          </Button>
        )}
      </div>
      <p className="text-caption text-muted-foreground">
        검증된 지식은 개발 지원 AI가 먼저 참고합니다. 확정은 문서를 올린 사람이 아닌 PM · PL이 합니다. 다른 프로젝트로 옮기면 검증이 풀립니다.
      </p>
      {error && <Callout tone="danger">{error}</Callout>}
    </section>
  );
}
