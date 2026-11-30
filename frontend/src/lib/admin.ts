// SI-K administration helpers (pure, tested).
import type { Organization } from "@/types/admin";

export const MIN_PASSWORD = 8; // backend/app/core/auth.py MIN_PASSWORD
const USERNAME = /^[\p{L}\p{N}_.-]{2,50}$/u;

/** The same checks the server makes, shown before sending. */
export function newUserProblems(f: { username: string; password: string; email?: string | null }): string[] {
  const out: string[] = [];
  if (!USERNAME.test(f.username.trim())) out.push("사용자 이름은 2~50자의 영문·숫자·한글과 - _ . 만 사용할 수 있습니다.");
  if (f.password.length < MIN_PASSWORD) out.push(`비밀번호는 ${MIN_PASSWORD}자 이상이어야 합니다.`);
  const em = (f.email ?? "").trim();
  if (em && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(em)) out.push("이메일 주소 형식이 올바르지 않습니다.");
  return out;
}

/** Organisations that may become the parent of `selfId`: active ones, never itself or one of its children. */
export function parentChoices(orgs: Organization[], selfId: string | null): Organization[] {
  if (!selfId) return orgs.filter((o) => o.active);
  const below = new Set<string>([selfId]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const o of orgs) {
      if (o.parent_id && below.has(o.parent_id) && !below.has(o.id)) {
        below.add(o.id);
        grew = true;
      }
    }
  }
  return orgs.filter((o) => o.active && !below.has(o.id));
}

/** "본부 › 개발팀" (stops on a loop or a missing parent). */
export function orgPath(orgs: Organization[], id: string | null): string {
  const byId = new Map(orgs.map((o) => [o.id, o]));
  const names: string[] = [];
  const seen = new Set<string>();
  let cur = id ? byId.get(id) : undefined;
  while (cur && !seen.has(cur.id)) {
    seen.add(cur.id);
    names.unshift(cur.name);
    cur = cur.parent_id ? byId.get(cur.parent_id) : undefined;
  }
  return names.join(" › ");
}

export const BACKUP_KIND_LABEL = { MANUAL: "수동 백업", DAILY: "정기 백업(매일, 30개 보관)", MIGRATION: "업데이트 전 자동 백업", OTHER: "기타" } as const;
export const BACKUP_FORMAT_LABEL = { SQLITE: "SQLite", POSTGRESQL: "PostgreSQL" } as const;
