"use client";

import { ChevronDown } from "lucide-react";
import { useState } from "react";
import { Button, Dialog, DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger, FormField, Textarea, notify } from "@/components/ui";
import { moveItem } from "@/services/workspace";
import type { WorkItem, WorkMove } from "@/types/workspace";

/** Status change of one of my items through the record's own API (PHASE 4). Only moves the backend offers are listed;
 *  a move that needs a note (defect "조치 완료") asks for it first. */
export function MoveMenu({ item, onMoved }: { item: WorkItem; onMoved: () => void }) {
  const [pending, setPending] = useState<WorkMove | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  if (!item.moves.length) return null;

  const run = async (m: WorkMove, text?: string) => {
    setBusy(true);
    try {
      await moveItem(item, m.to, text);
      notify.success(`"${item.title}" → ${m.label}`);
      setPending(null);
      setNote("");
      onMoved();
    } catch (e) {
      notify.error("상태를 바꾸지 못했습니다.", e instanceof Error ? e.message : undefined);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="sm" disabled={busy} aria-label={`${item.title} 상태 변경`}>
            {item.status_label ?? "상태"}
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent>
          <DropdownMenuLabel>상태 변경</DropdownMenuLabel>
          {item.moves.map((m) => (
            <DropdownMenuItem key={m.to} onSelect={() => (m.note ? setPending(m) : void run(m))}>
              {m.label}
              {m.note && <span className="ml-auto text-caption text-muted-foreground">메모 필요</span>}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog
        open={pending !== null}
        onClose={() => !busy && setPending(null)}
        title={pending ? `${pending.label}(으)로 변경` : ""}
        description={item.title}
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setPending(null)} disabled={busy}>
              취소
            </Button>
            <Button variant="primary" disabled={busy || !note.trim()} onClick={() => pending && void run(pending, note.trim())}>
              변경
            </Button>
          </>
        }
      >
        <FormField id="move-note" label="처리 내용" hint="결함 이력에 남습니다.">
          <Textarea id="move-note" value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} autoFocus />
        </FormField>
      </Dialog>
    </div>
  );
}
