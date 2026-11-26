"use client";

import { useState } from "react";
import { Alert, Badge, Button, Card, ConfirmDialog, EmptyState, Loading, cx } from "@/components/common/ui";
import { useAsync } from "@/hooks/useAsync";
import { formatDate, formatDateTime } from "@/lib/format";
import { PHASE_STATUSES, PHASE_STATUS_LABEL, PROJECT_ROLES, PROJECT_ROLE_LABEL, can, historyLine, phaseDateError } from "@/lib/si";
import {
  addMember,
  addPhase,
  applyPhaseTemplate,
  closeProject,
  deletePhase,
  getAccess,
  getOrgHistory,
  listMembers,
  listPhases,
  listUsers,
  removeMember,
  reopenProject,
  updateMember,
  updatePhase,
} from "@/services/si";
import type { Project } from "@/types/project";
import type { Member, Permission, Phase, PhaseInput, ProjectRole } from "@/types/si";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

function useAction(onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onDone();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run, setError };
}

// ---- members -----------------------------------------------------------------------------------------

function Members({ pid, perms, onChanged }: { pid: string; perms: Permission[]; onChanged: () => void }) {
  const manage = can(perms, "project.members");
  const { data, error, loading, reload } = useAsync(() => listMembers(pid), [pid]);
  const users = useAsync(() => (manage ? listUsers() : Promise.resolve([])), [manage]);
  const [form, setForm] = useState<{ user_id: string; project_role: ProjectRole; responsibility: string }>({ user_id: "", project_role: "MEMBER", responsibility: "" });
  const [removing, setRemoving] = useState<Member | null>(null);
  const act = useAction(() => {
    reload();
    onChanged();
  });
  const taken = new Set((data ?? []).map((m) => m.user_id));
  const candidates = (users.data ?? []).filter((u) => !taken.has(u.id));

  return (
    <Card title="프로젝트 구성원" action={<span className="muted text-xs">프로젝트 안의 권한은 이 역할로 정해집니다</span>}>
      {error && <Alert>{error.message}</Alert>}
      {act.error && <Alert>{act.error}</Alert>}
      {loading && !data && <Loading />}
      {data && (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800">
          {data.map((m) => (
            <li key={m.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <span className="min-w-24 font-medium">{m.display_name ?? m.username}</span>
              {manage ? (
                <select
                  aria-label={`${m.display_name} 역할`}
                  className="field w-32 py-1 text-sm"
                  value={m.project_role}
                  disabled={act.busy}
                  onChange={(e) => void act.run(() => updateMember(pid, m.id, { project_role: e.target.value as ProjectRole }))}
                >
                  {PROJECT_ROLES.map((r) => (
                    <option key={r} value={r}>
                      {PROJECT_ROLE_LABEL[r]}
                    </option>
                  ))}
                </select>
              ) : (
                <Badge className="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">{m.role_label}</Badge>
              )}
              <span className="muted min-w-0 flex-1 truncate text-xs">{m.responsibility ?? ""}</span>
              <span className="muted text-xs">{formatDate(m.joined_at)} 참여</span>
              {manage && (
                <Button variant="ghost" icon="trash" className="px-2 py-1" aria-label={`${m.display_name} 제외`} onClick={() => setRemoving(m)} disabled={act.busy} />
              )}
            </li>
          ))}
        </ul>
      )}
      {manage && (
        <form
          className="mt-3 flex flex-wrap items-end gap-2 border-t border-slate-100 pt-3 dark:border-slate-800"
          onSubmit={(e) => {
            e.preventDefault();
            if (!form.user_id) return act.setError("추가할 사용자를 고르세요.");
            void act
              .run(() => addMember(pid, { ...form, responsibility: form.responsibility.trim() || null }))
              .then((ok) => ok && setForm({ user_id: "", project_role: "MEMBER", responsibility: "" }));
          }}
        >
          <label className="text-xs">
            <span className="muted mb-1 block">사용자</span>
            <select className="field w-40 py-1.5 text-sm" value={form.user_id} onChange={(e) => setForm({ ...form, user_id: e.target.value })}>
              <option value="">{candidates.length ? "선택" : "추가할 사용자 없음"}</option>
              {candidates.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.display_name}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs">
            <span className="muted mb-1 block">역할</span>
            <select className="field w-32 py-1.5 text-sm" value={form.project_role} onChange={(e) => setForm({ ...form, project_role: e.target.value as ProjectRole })}>
              {PROJECT_ROLES.map((r) => (
                <option key={r} value={r}>
                  {PROJECT_ROLE_LABEL[r]}
                </option>
              ))}
            </select>
          </label>
          <label className="min-w-40 flex-1 text-xs">
            <span className="muted mb-1 block">담당 업무 (선택)</span>
            <input className="field py-1.5 text-sm" maxLength={500} value={form.responsibility} onChange={(e) => setForm({ ...form, responsibility: e.target.value })} />
          </label>
          <Button type="submit" icon="plus" loading={act.busy} disabled={!candidates.length}>
            추가
          </Button>
        </form>
      )}
      {manage && !candidates.length && users.data && (
        <p className="muted mt-2 text-xs">추가할 수 있는 다른 사용자 계정이 없습니다. 사용자 계정 추가는 이후 관리 화면에서 제공할 예정입니다.</p>
      )}
      <ConfirmDialog
        open={!!removing}
        title="구성원 제외"
        confirmLabel="제외"
        tone="danger"
        loading={act.busy}
        onCancel={() => setRemoving(null)}
        onConfirm={() => removing && void act.run(() => removeMember(pid, removing.id)).then(() => setRemoving(null))}
      >
        <p className="text-sm">
          <b>{removing?.display_name}</b> 님을 프로젝트에서 제외합니다. 이 프로젝트가 그 사용자에게 보이지 않게 됩니다. 참여 기록은 남습니다.
        </p>
      </ConfirmDialog>
    </Card>
  );
}

// ---- phases ------------------------------------------------------------------------------------------

function PhaseRow({ ph, current, edit, busy, onSave, onDelete }: { ph: Phase; current: boolean; edit: boolean; busy: boolean; onSave: (v: PhaseInput) => void; onDelete: () => void }) {
  const date = (k: "planned_start" | "planned_end" | "actual_start" | "actual_end", label: string) =>
    edit ? (
      <input
        type="date"
        aria-label={`${ph.name} ${label}`}
        className="field w-36 py-1 text-xs"
        defaultValue={ph[k] ?? ""}
        disabled={busy}
        onBlur={(e) => (e.target.value || null) !== ph[k] && onSave({ [k]: e.target.value || null })}
      />
    ) : (
      <span className="text-xs tabular-nums">{ph[k] ? formatDate(ph[k]) : "-"}</span>
    );
  return (
    <tr className={cx("border-t border-slate-100 align-middle dark:border-slate-800", current && "bg-indigo-50/60 dark:bg-indigo-500/10")}>
      <td className="py-2 pr-2 text-xs whitespace-nowrap tabular-nums">{ph.seq}</td>
      <td className="py-2 pr-2 font-medium whitespace-nowrap">
        {ph.name}
        {current && <Badge className="ml-1.5 bg-indigo-100 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300">현재</Badge>}
      </td>
      <td className="py-2 pr-2">
        {edit ? (
          <select aria-label={`${ph.name} 상태`} className="field w-24 py-1 text-xs" value={ph.status} disabled={busy} onChange={(e) => onSave({ status: e.target.value as Phase["status"] })}>
            {PHASE_STATUSES.map((s) => (
              <option key={s} value={s}>
                {PHASE_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
        ) : (
          <span className="text-xs">{PHASE_STATUS_LABEL[ph.status]}</span>
        )}
      </td>
      <td className="py-2 pr-2">
        <div className="flex items-center gap-1">
          {date("planned_start", "계획 시작")} ~ {date("planned_end", "계획 종료")}
        </div>
      </td>
      <td className="py-2 pr-2">
        <div className="flex items-center gap-1">
          {date("actual_start", "실적 시작")} ~ {date("actual_end", "실적 종료")}
        </div>
      </td>
      <td className="py-2 text-right">{edit && <Button variant="ghost" icon="trash" className="px-2 py-1" aria-label={`${ph.name} 삭제`} onClick={onDelete} disabled={busy} />}</td>
    </tr>
  );
}

function Phases({ pid, perms, onChanged }: { pid: string; perms: Permission[]; onChanged: () => void }) {
  const edit = can(perms, "project.edit");
  const { data, error, loading, reload } = useAsync(() => listPhases(pid), [pid]);
  const [name, setName] = useState("");
  const [deleting, setDeleting] = useState<Phase | null>(null);
  const [rev, setRev] = useState(0); // remounts the date inputs after a refused change
  const act = useAction(() => {
    reload();
    setRev((n) => n + 1);
    onChanged();
  });
  const save = (ph: Phase, v: PhaseInput) => {
    const merged = { ...ph, ...v };
    const msg = phaseDateError(merged.planned_start, merged.planned_end, "계획") ?? phaseDateError(merged.actual_start, merged.actual_end, "실적");
    if (msg) {
      act.setError(`${ph.name}: ${msg}`);
      setRev((n) => n + 1);
      return;
    }
    void act.run(() => updatePhase(pid, ph.id, v));
  };
  return (
    <Card title="프로젝트 단계" action={<span className="muted text-xs">‘현재’ 단계는 상태를 ‘진행 중’으로 둔 단계입니다 (날짜로 추정하지 않음)</span>}>
      {error && <Alert>{error.message}</Alert>}
      {act.error && <Alert>{act.error}</Alert>}
      {loading && !data && <Loading />}
      {data && data.phases.length === 0 && (
        <EmptyState
          icon="tasks"
          title="단계가 없습니다"
          description={`기본 단계(${data.template.join(" · ")})를 넣거나 직접 추가하세요.`}
          action={
            edit ? (
              <Button icon="plus" loading={act.busy} onClick={() => void act.run(() => applyPhaseTemplate(pid))}>
                기본 단계 넣기
              </Button>
            ) : undefined
          }
        />
      )}
      {data && data.phases.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[52rem] text-sm" key={rev}>
            <thead>
              <tr className="muted text-left text-xs whitespace-nowrap">
                <th className="py-1 pr-2 font-medium">순서</th>
                <th className="py-1 pr-2 font-medium">단계</th>
                <th className="py-1 pr-2 font-medium">상태</th>
                <th className="py-1 pr-2 font-medium">계획</th>
                <th className="py-1 pr-2 font-medium">실적</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.phases.map((ph) => (
                <PhaseRow key={ph.id} ph={ph} current={ph.id === data.current_phase_id} edit={edit} busy={act.busy} onSave={(v) => save(ph, v)} onDelete={() => setDeleting(ph)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {edit && data && (
        <form
          className="mt-3 flex gap-2 border-t border-slate-100 pt-3 dark:border-slate-800"
          onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return act.setError("단계 이름을 입력하세요.");
            void act.run(() => addPhase(pid, { name: name.trim() })).then((ok) => ok && setName(""));
          }}
        >
          <input className="field max-w-xs py-1.5 text-sm" placeholder="새 단계 이름 (예: 안정화)" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} aria-label="새 단계 이름" />
          <Button type="submit" variant="secondary" icon="plus" loading={act.busy}>
            단계 추가
          </Button>
        </form>
      )}
      <ConfirmDialog
        open={!!deleting}
        title="단계 삭제"
        confirmLabel="삭제"
        tone="danger"
        loading={act.busy}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && void act.run(() => deletePhase(pid, deleting.id)).then(() => setDeleting(null))}
      >
        <p className="text-sm">
          <b>{deleting?.name}</b> 단계를 목록에서 뺍니다. 변경 이력에는 남습니다.
        </p>
      </ConfirmDialog>
    </Card>
  );
}

// ---- closing + history -------------------------------------------------------------------------------

function Closing({ p, perms, onChanged }: { p: Project; perms: Permission[]; onChanged: () => void }) {
  const allowed = can(perms, "project.close");
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const act = useAction(onChanged);
  return (
    <Card title="프로젝트 종료">
      {act.error && <Alert>{act.error}</Alert>}
      {p.closed_at ? (
        <div className="space-y-2 text-sm">
          <p>
            <b>{formatDateTime(p.closed_at)}</b>에 종료했습니다.
          </p>
          {p.closing_note && <p className="rounded-lg bg-slate-50 p-3 whitespace-pre-wrap dark:bg-slate-800/60">{p.closing_note}</p>}
          {allowed && (
            <Button variant="secondary" icon="refresh" loading={act.busy} onClick={() => void act.run(() => reopenProject(p.id))}>
              다시 진행
            </Button>
          )}
        </div>
      ) : allowed ? (
        <div className="space-y-2">
          <p className="muted text-xs">상태를 ‘완료’로 바꾸고 종료일을 기록합니다. 기록은 그대로 남고, 언제든 다시 진행할 수 있습니다.</p>
          <textarea className="field min-h-16 text-sm" maxLength={5000} placeholder="종료 메모 (선택): 검수 결과, 남은 사항 등" value={note} onChange={(e) => setNote(e.target.value)} aria-label="종료 메모" />
          <Button variant="secondary" icon="check" onClick={() => setConfirm(true)} disabled={p.status === "ARCHIVED"}>
            프로젝트 종료
          </Button>
          {p.status === "ARCHIVED" && <p className="muted text-xs">보관된 프로젝트는 보관을 해제한 뒤 종료할 수 있습니다.</p>}
        </div>
      ) : (
        <p className="muted text-sm">진행 중입니다. 종료는 프로젝트 PM이 할 수 있습니다.</p>
      )}
      <ConfirmDialog
        open={confirm}
        title="프로젝트 종료"
        confirmLabel="종료"
        loading={act.busy}
        onCancel={() => setConfirm(false)}
        onConfirm={() => void act.run(() => closeProject(p.id, note)).then(() => setConfirm(false))}
      >
        <p className="text-sm">
          <b>{p.name}</b> 프로젝트를 종료합니다. 회의록·업무 등 기록은 바뀌지 않습니다.
        </p>
      </ConfirmDialog>
    </Card>
  );
}

function History({ pid, tick, members }: { pid: string; tick: number; members: Member[] }) {
  const { data, error } = useAsync(() => Promise.all([getOrgHistory(pid), listPhases(pid)]), [pid, tick]);
  const names = Object.fromEntries([
    // a deleted phase is no longer listed: its name comes from its own history (oldest first, so the latest name wins)
    ...[...(data?.[0] ?? [])].reverse().filter((h) => h.target_type === "PROJECT_PHASE" && h.field === "name" && h.new_value).map((h) => [h.target_id, h.new_value as string]),
    ...members.map((m) => [m.id, m.display_name ?? m.username ?? ""]),
    ...(data?.[1].phases ?? []).map((ph) => [ph.id, ph.name]),
  ]);
  const rows = data?.[0];
  return (
    <Card title="변경 이력">
      {error && <Alert>{error.message}</Alert>}
      {rows && rows.length === 0 && <p className="muted text-sm">아직 변경 이력이 없습니다.</p>}
      {rows && rows.length > 0 && (
        <ul className="max-h-80 space-y-1.5 overflow-y-auto text-sm">
          {rows.map((h) => (
            <li key={h.id} className="flex flex-wrap gap-x-2">
              <span className="muted w-32 shrink-0 text-xs tabular-nums">{formatDateTime(h.at)}</span>
              <span className="min-w-0 flex-1">{historyLine(h, names)}</span>
              <span className="muted text-xs">{h.changed_by}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function ProjectOrgTab({ p, onChanged }: { p: Project; onChanged: () => void }) {
  const access = useAsync(() => getAccess(p.id), [p.id]);
  const allMembers = useAsync(() => listMembers(p.id, true), [p.id]);
  const [tick, setTick] = useState(0);
  const changed = () => {
    setTick((n) => n + 1);
    allMembers.reload();
    onChanged();
  };
  if (access.error) return <Alert>{access.error.message}</Alert>;
  if (!access.data) return <Loading />;
  const perms = access.data.permissions ?? [];
  return (
    <div className="space-y-4">
      <p className="muted text-xs">
        내 역할: 시스템 {access.data.role_label}
        {access.data.project_role ? ` · 이 프로젝트 ${PROJECT_ROLE_LABEL[access.data.project_role]}` : " · 이 프로젝트 구성원 아님(관리자 권한으로 보는 중)"}
      </p>
      <Members pid={p.id} perms={perms} onChanged={changed} />
      <Phases pid={p.id} perms={perms} onChanged={() => setTick((n) => n + 1)} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Closing p={p} perms={perms} onChanged={changed} />
        <History pid={p.id} tick={tick} members={allMembers.data ?? []} />
      </div>
    </div>
  );
}
