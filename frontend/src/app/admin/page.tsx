"use client";

import { useState } from "react";
import { Alert, Badge, Button, Card, EmptyState, Field, Loading, PageHeader, Tabs } from "@/components/common/ui";
import { Modal } from "@/components/project/ProjectDialogs";
import { useAsync } from "@/hooks/useAsync";
import { BACKUP_FORMAT_LABEL, BACKUP_KIND_LABEL, MIN_PASSWORD, newUserProblems, orgPath, parentChoices } from "@/lib/admin";
import { formatBytes, formatDateTime } from "@/lib/format";
import {
  createBackup,
  createOrg,
  createUser,
  getPolicy,
  listBackups,
  listOrgs,
  listUsers,
  previewRestore,
  resetPassword,
  savePolicy,
  updateOrg,
  updateUser,
} from "@/services/admin";
import { getAccess } from "@/services/si";
import type { AdminUser, Organization, RestorePreview } from "@/types/admin";
import type { SystemRole } from "@/types/si";

type Tab = "users" | "orgs" | "policy" | "backups";
const ROLES: { id: SystemRole; label: string; hint: string }[] = [
  { id: "MEMBER", label: "구성원", hint: "배정된 프로젝트에서만 일합니다." },
  { id: "PL", label: "PL", hint: "프로젝트 안의 권한은 프로젝트 역할로 정합니다." },
  { id: "PM", label: "PM", hint: "새 프로젝트를 만들 수 있습니다." },
  { id: "ADMIN", label: "관리자", hint: "모든 프로젝트와 관리 기능을 씁니다." },
];
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

export default function AdminPage() {
  const access = useAsync(() => getAccess(), []);
  const [tab, setTab] = useState<Tab>("users");
  if (access.loading) return <Loading />;
  if (access.error) return <Alert>{access.error.message}</Alert>;
  if (access.data?.system_role !== "ADMIN")
    return (
      <div className="space-y-4">
        <PageHeader title="관리" />
        <Alert tone="warning" title="관리자만 사용할 수 있는 화면입니다">사용자·조직·승인 정책·백업은 시스템 관리자가 관리합니다.</Alert>
      </div>
    );
  return (
    <div className="space-y-4">
      <PageHeader title="관리" description="사용자 계정, 조직, 승인 정책, 데이터베이스 백업을 관리합니다. 계정과 조직은 지우지 않고 사용 중지합니다." />
      <Tabs
        tabs={[
          { id: "users", label: "사용자" },
          { id: "orgs", label: "조직" },
          { id: "policy", label: "승인 정책" },
          { id: "backups", label: "백업" },
        ]}
        value={tab}
        onChange={setTab}
      />
      {tab === "users" && <UsersTab meId={access.data.user_id} />}
      {tab === "orgs" && <OrgsTab />}
      {tab === "policy" && <PolicyTab />}
      {tab === "backups" && <BackupsTab />}
    </div>
  );
}

// ---- users -------------------------------------------------------------------------------------------------

function UsersTab({ meId }: { meId: string }) {
  const users = useAsync(() => listUsers(), []);
  const orgs = useAsync(() => listOrgs(), []);
  const [editing, setEditing] = useState<AdminUser | "new" | null>(null);
  const [pwFor, setPwFor] = useState<AdminUser | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const toggle = async (u: AdminUser) => {
    setError(null);
    setNotice(null);
    try {
      await updateUser(u.id, { disabled: !u.disabled });
      setNotice(u.disabled ? `${u.username} 계정을 다시 사용합니다.` : `${u.username} 계정을 사용 중지했습니다. 로그인할 수 없고 기록은 그대로 남습니다.`);
      users.reload();
    } catch (e) {
      setError(errText(e));
    }
  };
  if (users.loading) return <Loading />;
  if (users.error) return <Alert>{users.error.message}</Alert>;
  const list = users.data ?? [];
  return (
    <Card title={`사용자 ${list.length}명`} action={<Button onClick={() => setEditing("new")}>사용자 추가</Button>}>
      <div className="space-y-3">
        <p className="muted text-xs">
          시스템 역할은 &lsquo;새 프로젝트를 만들 수 있는지&rsquo;와 관리 기능만 정합니다. 프로젝트 안에서 할 수 있는 일은 각 프로젝트의 구성원 역할(PM·PL·구성원·테스트 담당)로 정합니다.
        </p>
        {error && <Alert>{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="muted text-left text-xs">
              <tr>
                <th className="py-2">사용자</th>
                <th>역할</th>
                <th>조직</th>
                <th>프로젝트</th>
                <th>마지막 로그인</th>
                <th>상태</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {list.map((u) => (
                <tr key={u.id} className={u.disabled ? "opacity-60" : undefined}>
                  <td className="py-2">
                    <p className="font-medium">
                      {u.display_name || u.username}
                      {u.id === meId && <span className="muted ml-1 text-xs">(나)</span>}
                    </p>
                    <p className="muted text-xs">
                      {u.username}
                      {u.email ? ` · ${u.email}` : ""}
                    </p>
                  </td>
                  <td>{u.role_label}</td>
                  <td>{u.organization_id ? orgPath(orgs.data ?? [], u.organization_id) || u.organization_name : "-"}</td>
                  <td>{u.projects}</td>
                  <td className="muted text-xs">{u.last_login_at ? formatDateTime(u.last_login_at) : "없음"}</td>
                  <td>{u.disabled ? <Badge className="bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">사용 중지</Badge> : <Badge className="bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">사용</Badge>}</td>
                  <td className="space-x-1 text-right whitespace-nowrap">
                    <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setEditing(u)}>
                      수정
                    </Button>
                    <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setPwFor(u)}>
                      비밀번호
                    </Button>
                    {u.id !== meId && (
                      <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => toggle(u)}>
                        {u.disabled ? "다시 사용" : "사용 중지"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {editing && (
        <UserDialog
          user={editing === "new" ? null : editing}
          orgs={(orgs.data ?? []).filter((o) => o.active)}
          onClose={() => setEditing(null)}
          onSaved={(msg) => {
            setEditing(null);
            setNotice(msg);
            users.reload();
          }}
        />
      )}
      {pwFor && <PasswordDialog user={pwFor} onClose={() => setPwFor(null)} onDone={(msg) => (setPwFor(null), setNotice(msg))} />}
    </Card>
  );
}

function UserDialog({ user, orgs, onClose, onSaved }: { user: AdminUser | null; orgs: Organization[]; onClose: () => void; onSaved: (msg: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<SystemRole>(user?.system_role ?? "MEMBER");
  const [name, setName] = useState(user?.display_name ?? "");
  const [email, setEmail] = useState(user?.email ?? "");
  const [org, setOrg] = useState(user?.organization_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const problems = user ? (email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim()) ? ["이메일 주소 형식이 올바르지 않습니다."] : []) : newUserProblems({ username, password, email });
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const common = { role, display_name: name.trim() || null, email: email.trim() || null, organization_id: org || null };
      if (user) {
        await updateUser(user.id, common);
        onSaved(`${user.username} 정보를 저장했습니다.`);
      } else {
        const u = await createUser({ username: username.trim(), password, ...common });
        onSaved(`${u.username} 계정을 만들었습니다. 처음 비밀번호를 본인에게 직접 알려 주고, 로그인한 뒤 설정에서 바꾸게 하세요.`);
      }
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={user ? `사용자 수정 — ${user.username}` : "사용자 추가"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            취소
          </Button>
          <Button onClick={save} disabled={busy || problems.length > 0}>
            {user ? "저장" : "만들기"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {!user && (
          <>
            <Field label="사용자 이름 (로그인 ID)" required htmlFor="u-name">
              <input id="u-name" className="field" autoComplete="off" maxLength={50} value={username} onChange={(e) => setUsername(e.target.value)} />
            </Field>
            <Field label="처음 비밀번호" required htmlFor="u-pw" hint={`${MIN_PASSWORD}자 이상. 사용자가 로그인한 뒤 바꿉니다. 기록(감사 로그)에는 남지 않습니다.`}>
              <input id="u-pw" type="password" className="field" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
          </>
        )}
        <Field label="시스템 역할" htmlFor="u-role" hint={ROLES.find((r) => r.id === role)?.hint}>
          <select id="u-role" className="field" value={role} onChange={(e) => setRole(e.target.value as SystemRole)}>
            {ROLES.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="표시 이름" htmlFor="u-display" hint="회의록 업무의 담당자 이름과 같으면 그 업무의 상태를 직접 바꿀 수 있습니다.">
          <input id="u-display" className="field" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="이메일" htmlFor="u-email">
          <input id="u-email" className="field" maxLength={200} value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="조직" htmlFor="u-org">
          <select id="u-org" className="field" value={org} onChange={(e) => setOrg(e.target.value)}>
            <option value="">없음</option>
            {orgs.map((o) => (
              <option key={o.id} value={o.id}>
                {orgPath(orgs, o.id)}
              </option>
            ))}
          </select>
        </Field>
        {problems.length > 0 && (username || password || email) && (
          <Alert tone="warning">
            {problems.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </Alert>
        )}
        {error && <Alert>{error}</Alert>}
      </div>
    </Modal>
  );
}

function PasswordDialog({ user, onClose, onDone }: { user: AdminUser; onClose: () => void; onDone: (msg: string) => void }) {
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone((await resetPassword(user.id, pw)).message);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={`비밀번호 바꾸기 — ${user.username}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            취소
          </Button>
          <Button onClick={save} disabled={busy || pw.length < MIN_PASSWORD}>
            바꾸기
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="새 비밀번호" htmlFor="pw-new" hint={`${MIN_PASSWORD}자 이상. 바꾸면 그 사용자는 모든 기기에서 로그아웃됩니다.`}>
          <input id="pw-new" type="password" className="field" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        </Field>
        {error && <Alert>{error}</Alert>}
      </div>
    </Modal>
  );
}

// ---- organisations ------------------------------------------------------------------------------------------

function OrgsTab() {
  const orgs = useAsync(() => listOrgs(), []);
  const [editing, setEditing] = useState<Organization | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (orgs.loading) return <Loading />;
  if (orgs.error) return <Alert>{orgs.error.message}</Alert>;
  const list = orgs.data ?? [];
  const toggle = async (o: Organization) => {
    setError(null);
    try {
      await updateOrg(o.id, { active: !o.active });
      orgs.reload();
    } catch (e) {
      setError(errText(e));
    }
  };
  return (
    <Card title={`조직 ${list.filter((o) => o.active).length}개`} action={<Button onClick={() => setEditing("new")}>조직 추가</Button>}>
      {error && <Alert>{error}</Alert>}
      {list.length === 0 ? (
        <EmptyState icon="folder" title="등록된 조직이 없습니다" description="부서·팀을 등록하면 사용자에게 소속을 지정할 수 있습니다." />
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {list.map((o) => (
            <li key={o.id} className={`flex flex-wrap items-center gap-2 py-2 ${o.active ? "" : "opacity-60"}`}>
              <div className="min-w-0 flex-1">
                <p className="font-medium">{orgPath(list, o.id)}</p>
                <p className="muted text-xs">
                  {o.code ? `코드 ${o.code} · ` : ""}사용자 {o.users}명{o.active ? "" : " · 사용 중지"}
                </p>
              </div>
              <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => setEditing(o)}>
                수정
              </Button>
              <Button variant="ghost" className="px-2 py-1 text-xs" onClick={() => toggle(o)}>
                {o.active ? "사용 중지" : "다시 사용"}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <OrgDialog
          org={editing === "new" ? null : editing}
          orgs={list}
          onClose={() => setEditing(null)}
          onSaved={() => {
            setEditing(null);
            orgs.reload();
          }}
        />
      )}
    </Card>
  );
}

function OrgDialog({ org, orgs, onClose, onSaved }: { org: Organization | null; orgs: Organization[]; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(org?.name ?? "");
  const [code, setCode] = useState(org?.code ?? "");
  const [parent, setParent] = useState(org?.parent_id ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const choices = parentChoices(orgs, org?.id ?? null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = { name: name.trim(), code: code.trim() || null, parent_id: parent || null };
      if (org) await updateOrg(org.id, body);
      else await createOrg(body);
      onSaved();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={org ? "조직 수정" : "조직 추가"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            취소
          </Button>
          <Button onClick={save} disabled={busy || !name.trim()}>
            저장
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="조직 이름" required htmlFor="o-name">
          <input id="o-name" className="field" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="조직 코드" htmlFor="o-code" hint="선택. 다른 조직과 겹칠 수 없습니다.">
          <input id="o-code" className="field" maxLength={50} value={code} onChange={(e) => setCode(e.target.value)} />
        </Field>
        <Field label="상위 조직" htmlFor="o-parent">
          <select id="o-parent" className="field" value={parent} onChange={(e) => setParent(e.target.value)}>
            <option value="">없음 (최상위)</option>
            {choices.map((o) => (
              <option key={o.id} value={o.id}>
                {orgPath(orgs, o.id)}
              </option>
            ))}
          </select>
        </Field>
        {error && <Alert>{error}</Alert>}
      </div>
    </Modal>
  );
}

// ---- approval policy -------------------------------------------------------------------------------------------

function PolicyTab() {
  const policy = useAsync(() => getPolicy(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (policy.loading) return <Loading />;
  if (policy.error) return <Alert>{policy.error.message}</Alert>;
  const set = async (key: string, value: boolean) => {
    setBusy(true);
    setError(null);
    try {
      policy.setData(await savePolicy({ [key]: value }));
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="승인 정책">
      <div className="space-y-3">
        <p className="muted text-xs">권한표(코드에 정해진 역할별 권한) 위에 더하는 규칙입니다. 바꾸면 곧바로 모든 프로젝트에 적용되고, 바꾼 내용은 감사 로그에 남습니다.</p>
        {error && <Alert>{error}</Alert>}
        {policy.data?.items.map((it) => (
          <label key={it.key} className="flex items-start gap-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <input type="checkbox" className="mt-1" checked={it.value} disabled={busy} onChange={(e) => set(it.key, e.target.checked)} />
            <span>
              <span className="block text-sm font-medium">{it.label}</span>
              <span className="muted block text-xs">
                {it.key === "pl_can_approve_requirements"
                  ? "끄면 요구사항 승인·기각은 프로젝트 PM(과 관리자)만 할 수 있습니다."
                  : "켜면 승인 요청을 만든 사람은 그 요청을 승인할 수 없고, 다른 승인자가 처리해야 합니다(기각은 할 수 있습니다)."}
                {" "}기본값: {it.default ? "켜짐" : "꺼짐"}
              </span>
            </span>
          </label>
        ))}
      </div>
    </Card>
  );
}

// ---- backups --------------------------------------------------------------------------------------------------------

function BackupsTab() {
  const backups = useAsync(() => listBackups(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [preview, setPreview] = useState<RestorePreview | null>(null);
  const [previewing, setPreviewing] = useState<string | null>(null);
  const make = async () => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const b = await createBackup();
      setNotice(`백업을 만들었습니다: ${b.name} (${formatBytes(b.size)}, 파일 검사 정상)`);
      backups.reload();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const look = async (name: string) => {
    setPreviewing(name);
    setError(null);
    try {
      setPreview(await previewRestore(name));
    } catch (e) {
      setError(errText(e));
    } finally {
      setPreviewing(null);
    }
  };
  if (backups.loading) return <Loading />;
  if (backups.error) return <Alert>{backups.error.message}</Alert>;
  const list = backups.data?.backups ?? [];
  return (
    <Card title={`백업 ${list.length}개`} action={<Button onClick={make} disabled={busy}>{busy ? "백업하는 중…" : "지금 백업"}</Button>}>
      <div className="space-y-3">
        <p className="muted text-xs">
          {backups.data?.directory} 폴더의 백업입니다. 앱이 실행 중이어도 일관된 사본을 만듭니다. 복원은 앱이 직접 하지 않습니다. 미리보기로 지금 DB와의 차이를 확인한 뒤, 앱을 멈추고 안내된 순서대로 복원하세요.
        </p>
        {error && <Alert>{error}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}
        {list.length === 0 ? (
          <EmptyState icon="file" title="백업이 없습니다" />
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {list.map((b) => (
              <li key={b.name} className="flex flex-wrap items-center gap-2 py-2">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-mono text-xs">{b.name}</p>
                  <p className="muted text-xs">
                    {BACKUP_KIND_LABEL[b.kind]}
                    {b.format ? ` · ${BACKUP_FORMAT_LABEL[b.format]}` : ""} · {formatBytes(b.size)} · {formatDateTime(b.modified_at)}
                  </p>
                </div>
                <Button variant="secondary" className="px-2 py-1 text-xs" onClick={() => look(b.name)} disabled={previewing !== null}>
                  {previewing === b.name ? "확인하는 중…" : "복원 미리보기"}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {preview && <PreviewDialog p={preview} onClose={() => setPreview(null)} />}
    </Card>
  );
}

function PreviewDialog({ p, onClose }: { p: RestorePreview; onClose: () => void }) {
  const changed = p.tables.filter((t) => t.backup !== t.current);
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={`복원 미리보기 — ${p.name}`}
      footer={
        <Button variant="secondary" onClick={onClose}>
          닫기
        </Button>
      }
    >
      <div className="space-y-3 text-sm">
        <p>
          파일 검사: <strong>{p.integrity === "ok" ? "정상" : p.integrity}</strong> · DB 구조 버전 백업 {p.backup_schema_version ?? "-"} / 현재 {p.current_schema_version ?? "-"} · 건수가 다른 테이블{" "}
          {p.changed_tables}개
        </p>
        {p.warnings.map((w) => (
          <Alert key={w} tone="warning">
            {w}
          </Alert>
        ))}
        {changed.length > 0 && (
          <div className="max-h-64 overflow-y-auto">
            <table className="w-full text-xs">
              <thead className="muted text-left">
                <tr>
                  <th className="py-1">테이블</th>
                  <th className="text-right">백업</th>
                  <th className="text-right">현재</th>
                  <th className="text-right">차이</th>
                </tr>
              </thead>
              <tbody>
                {changed.map((t) => (
                  <tr key={t.table}>
                    <td className="py-0.5 font-mono">{t.table}</td>
                    <td className="text-right">{t.backup ?? "없음"}</td>
                    <td className="text-right">{t.current ?? "없음"}</td>
                    <td className="text-right">{t.difference > 0 ? `+${t.difference}` : t.difference}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div>
          <p className="font-medium">복원 순서 (직접 실행)</p>
          <ol className="muted mt-1 list-decimal space-y-0.5 pl-5 text-xs">
            {p.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </div>
      </div>
    </Modal>
  );
}
