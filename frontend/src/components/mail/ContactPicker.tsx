"use client";

import { useAsync } from "@/hooks/useAsync";
import { listContacts } from "@/services/mail";

/** "연락처에서 추가" select: picking a contact hands its address to the caller and resets. */
export function ContactPicker({ onPick, projectId, label = "연락처에서 추가" }: { onPick: (email: string) => void; projectId?: string | null; label?: string }) {
  const { data } = useAsync(() => listContacts(), []);
  if (!data?.length) return null;
  const mine = projectId ? data.filter((c) => c.project_id === projectId) : [];
  const rest = data.filter((c) => !mine.includes(c));
  const option = (c: (typeof data)[number]) => (
    <option key={c.id} value={c.email}>
      {c.name}
      {c.organization ? ` (${c.organization})` : ""} — {c.email}
    </option>
  );
  return (
    <select
      className="field mt-1.5 py-1 text-xs"
      value=""
      aria-label={label}
      onChange={(e) => {
        if (e.target.value) onPick(e.target.value);
      }}
    >
      <option value="">{label}</option>
      {mine.length > 0 && <optgroup label="이 프로젝트 담당">{mine.map(option)}</optgroup>}
      {mine.length > 0 ? <optgroup label="그 외">{rest.map(option)}</optgroup> : rest.map(option)}
    </select>
  );
}
