"""SI-D: WBS & schedule (design docs/SI-B-design.md §2-3, §4-3).

* Tree: parent_id + seq. The display code (1, 1.2, 1.2.3) follows the tree order and is computed on
  read, so it can never disagree with the tree.
* A node with children is a SUMMARY: its dates, progress and status are computed from the children.
  Progress = weighted mean of the leaf tasks' progress; weight = the item's `weight` or else its planned
  days (end − start + 1) or else 1. Cancelled tasks and milestones do not count. Summary status: all done
  → DONE, any started → IN_PROGRESS, …
* Dependencies (FS/SS/FF/SF + lag) only between non-summary items, same project, no cycles.
* Delay (computed, never stored): OVERDUE (planned end passed, not done), BEHIND (in its planned window,
  progress behind the elapsed share by ≥ 20 points), LATE_START (planned start passed, not started),
  CHAIN (a predecessor's expected dates push this not-yet-started item). Expected dates are propagated
  along the dependencies in topological order → a forecast end per item and for the project.
* Baseline: the first baseline is set directly by a PM; later changes go through an approval request
  (kind WBS_BASELINE) and are applied only when a PM approves.
Nothing here is decided by AI.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ActionItem, ActionItemHistory, ApprovalRequest, Meeting, Project, ProjectMember, ProjectPhase, User, WbsDependency, WbsItem, utcnow
from app.services.si import SIError
from app.services.si import history as hist

KINDS = ("TASK", "MILESTONE")
STATUSES = ("NOT_STARTED", "IN_PROGRESS", "DONE", "ON_HOLD", "CANCELLED")
CLOSED = ("DONE", "CANCELLED")
DEP_TYPES = ("FS", "SS", "FF", "SF")
BEHIND_GAP = 20  # percentage points
MAX_LAG = 365
APPROVAL_KIND = "WBS_BASELINE"
STATUS_LABEL = {"NOT_STARTED": "시작 전", "IN_PROGRESS": "진행 중", "DONE": "완료", "ON_HOLD": "보류", "CANCELLED": "취소"}
EDIT_FIELDS = ("title", "description", "kind", "assignee_user_id", "assignee_name", "phase_id", "planned_start", "planned_end", "actual_start",
               "actual_end", "progress", "status", "weight")
SELF_FIELDS = ("progress", "status", "actual_start", "actual_end")  # what an assignee without wbs.edit may change


def _days(s: date | None, e: date | None) -> int | None:
    return (e - s).days + 1 if s and e else None


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


# ---- load + compute ---------------------------------------------------------------------------------------


@dataclass
class Node:
    item: WbsItem
    children: list[Node] = field(default_factory=list)
    code: str = ""
    depth: int = 0
    # computed
    planned_start: date | None = None
    planned_end: date | None = None
    actual_start: date | None = None
    actual_end: date | None = None
    baseline_start: date | None = None
    baseline_end: date | None = None
    progress: float = 0.0
    status: str = "NOT_STARTED"
    weight: float = 0.0  # effective (summary: sum of its leaves)
    exp_start: date | None = None
    exp_end: date | None = None
    delay: dict | None = None
    preds: list[dict] = field(default_factory=list)
    succs: list[dict] = field(default_factory=list)

    @property
    def summary(self) -> bool:
        return bool(self.children)


def _items(db: Session, project_id: str) -> list[WbsItem]:
    return list(db.scalars(select(WbsItem).where(WbsItem.project_id == project_id, WbsItem.deleted_at.is_(None)).order_by(WbsItem.seq, WbsItem.created_at)))


def _deps(db: Session, project_id: str, alive: set[str] | None = None) -> list[WbsDependency]:
    rows = list(db.scalars(select(WbsDependency).where(WbsDependency.project_id == project_id, WbsDependency.deleted_at.is_(None))))
    return [d for d in rows if alive is None or (d.predecessor_id in alive and d.successor_id in alive)]


def leaf_weight(it: WbsItem) -> float:
    if it.kind == "MILESTONE" or it.status == "CANCELLED":
        return 0.0
    if it.weight is not None:
        return float(it.weight)
    return float(_days(it.planned_start, it.planned_end) or 1)


def _roll(n: Node) -> None:
    """Post-order: leaf values from the item, summary values from the children."""
    it = n.item
    if not n.children:
        n.planned_start, n.planned_end = it.planned_start, it.planned_end
        n.actual_start, n.actual_end = it.actual_start, it.actual_end
        n.baseline_start, n.baseline_end = it.baseline_start, it.baseline_end
        n.status = it.status
        n.progress = 100.0 if it.status == "DONE" else float(it.progress or 0)
        n.weight = leaf_weight(it)
        return
    for c in n.children:
        _roll(c)
    live = [c for c in n.children if c.status != "CANCELLED"]
    pick = lambda xs, f: f(xs) if xs else None  # noqa: E731
    n.planned_start = pick([c.planned_start for c in live if c.planned_start], min)
    n.planned_end = pick([c.planned_end for c in live if c.planned_end], max)
    n.actual_start = pick([c.actual_start for c in live if c.actual_start], min)
    n.actual_end = pick([c.actual_end for c in live if c.actual_end], max) if live and all(c.status in CLOSED for c in live) else None
    n.baseline_start = pick([c.baseline_start for c in live if c.baseline_start], min)
    n.baseline_end = pick([c.baseline_end for c in live if c.baseline_end], max)
    n.weight = sum(c.weight for c in live)
    if n.weight > 0:
        n.progress = sum(c.progress * c.weight for c in live if c.weight > 0) / n.weight
    else:  # only milestones (or nothing): share of milestones done
        ms = [c for c in live if c.item.kind == "MILESTONE" or not c.weight]
        n.progress = 100.0 * sum(1 for c in ms if c.status == "DONE") / len(ms) if ms else 0.0
    if not live:
        n.status = "CANCELLED"
    elif all(c.status == "DONE" for c in live):
        n.status = "DONE"
    elif any(c.status in ("IN_PROGRESS", "DONE") or c.progress > 0 for c in live):
        n.status = "IN_PROGRESS"
    elif all(c.status == "ON_HOLD" for c in live):
        n.status = "ON_HOLD"
    else:
        n.status = "NOT_STARTED"


def _expected(n: Node, today: date) -> tuple[date | None, date | None]:
    """Expected start/end of a leaf from its own record (before the dependency push)."""
    it = n.item
    if it.status == "DONE":
        return it.actual_start or it.planned_start, it.actual_end or it.planned_end
    s = it.actual_start or (max(it.planned_start, today) if it.planned_start and it.status == "NOT_STARTED" else it.planned_start)
    e = it.planned_end
    if e and today > e:
        e = today  # not done yet: it cannot end before today
    if s and e and it.planned_start and it.planned_end and s > it.planned_start and not it.actual_start:
        e = max(e, s + timedelta(days=(it.planned_end - it.planned_start).days))  # a late start keeps the planned duration
    return s, e


def _propagate(nodes: dict[str, Node], deps: list[WbsDependency], today: date, extra: dict[str, int] | None = None) -> None:
    """Expected dates along the dependencies (Kahn order) and the CHAIN delays they cause.
    `extra` (SI-E what-if): additional work days added to some leaves before propagating."""
    for n in nodes.values():
        if not n.summary:
            n.exp_start, n.exp_end = _expected(n, today)
            if extra and extra.get(n.item.id) and n.exp_end:
                n.exp_end = n.exp_end + timedelta(days=extra[n.item.id])
    indeg: dict[str, int] = defaultdict(int)
    out: dict[str, list[WbsDependency]] = defaultdict(list)
    for d in deps:
        indeg[d.successor_id] += 1
        out[d.predecessor_id].append(d)
    queue = [i for i, n in nodes.items() if not n.summary and indeg[i] == 0]
    pushes: dict[str, list[tuple[int, Node, str]]] = defaultdict(list)
    while queue:
        pid = queue.pop()
        p = nodes[pid]
        for d in out[pid]:
            s = nodes[d.successor_id]
            if p.item.status != "CANCELLED" and s.item.status not in CLOSED:
                lag = timedelta(days=d.lag_days or 0)
                if d.dep_type in ("FS", "SS"):
                    base = (p.exp_end + timedelta(days=1) if p.exp_end else None) if d.dep_type == "FS" else p.exp_start
                    if base and s.exp_start and s.item.status == "NOT_STARTED" and base + lag > s.exp_start:
                        shift = (base + lag - s.exp_start).days
                        s.exp_start = base + lag
                        s.exp_end = s.exp_end + timedelta(days=shift) if s.exp_end else None
                        pushes[s.item.id].append((shift, p, d.dep_type))
                else:  # FF / SF constrain the end
                    base = p.exp_end if d.dep_type == "FF" else p.exp_start
                    if base and s.exp_end and base + lag > s.exp_end:
                        shift = (base + lag - s.exp_end).days
                        s.exp_end = base + lag
                        pushes[s.item.id].append((shift, p, d.dep_type))
            indeg[d.successor_id] -= 1
            if indeg[d.successor_id] == 0:
                queue.append(d.successor_id)
    for sid, ps in pushes.items():
        n = nodes[sid]
        if n.delay is None:  # an own delay (overdue / behind / late start) is reported first
            shift, p, t = max(ps, key=lambda x: x[0])
            n.delay = {"kind": "CHAIN", "days": shift, "label": f"선행 작업 '{p.item.title}'({t}) 때문에 {shift}일 밀릴 예정", "by": p.item.id}


def _own_delay(n: Node, today: date) -> dict | None:
    it = n.item
    if it.status in CLOSED or it.status == "ON_HOLD" and not (it.planned_end and today > it.planned_end):
        return None
    if it.planned_end and today > it.planned_end:
        days = (today - it.planned_end).days
        return {"kind": "OVERDUE", "days": days, "label": f"계획 종료일 {days}일 지남"}
    if it.kind == "TASK" and it.status != "NOT_STARTED" and it.planned_start and it.planned_end and it.planned_start <= today:
        total = _days(it.planned_start, it.planned_end) or 1
        expected = min(100.0, 100.0 * ((today - it.planned_start).days + 1) / total)
        gap = expected - float(it.progress or 0)
        if gap >= BEHIND_GAP:
            return {"kind": "BEHIND", "days": 0, "gap": round(gap), "label": f"예상 진행률 {round(expected)}% 대비 {round(gap)}%p 부족"}
    if it.status == "NOT_STARTED" and it.planned_start and today > it.planned_start:
        days = (today - it.planned_start).days
        return {"kind": "LATE_START", "days": days, "label": f"시작 예정일 {days}일 지남"}
    return None


@dataclass
class Plan:
    project: Project
    today: date
    roots: list[Node]
    nodes: dict[str, Node]
    deps: list[WbsDependency]


def build(db: Session, project_id: str, today: date | None = None, extra: dict[str, int] | None = None) -> Plan:
    p = db.get(Project, project_id)
    if p is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    today = today or date.today()
    items = _items(db, project_id)
    nodes = {it.id: Node(it) for it in items}
    roots: list[Node] = []
    for it in items:
        parent = nodes.get(it.parent_id) if it.parent_id else None
        (parent.children if parent else roots).append(nodes[it.id])

    def number(ns: list[Node], prefix: str, depth: int) -> None:
        for i, n in enumerate(ns, start=1):
            n.code, n.depth = f"{prefix}{i}", depth
            number(n.children, f"{n.code}.", depth + 1)

    number(roots, "", 0)
    for r in roots:
        _roll(r)
    deps = _deps(db, project_id, set(nodes))
    for n in nodes.values():
        if not n.summary:
            n.delay = _own_delay(n, today)
    _propagate(nodes, deps, today, extra)
    for d in deps:
        pr, su = nodes[d.predecessor_id], nodes[d.successor_id]
        su.preds.append({"id": d.id, "item_id": pr.item.id, "code": pr.code, "title": pr.item.title, "type": d.dep_type, "lag_days": d.lag_days})
        pr.succs.append({"id": d.id, "item_id": su.item.id, "code": su.code, "title": su.item.title, "type": d.dep_type, "lag_days": d.lag_days})

    def summarise(n: Node) -> None:  # summary: worst child delay + expected window
        for c in n.children:
            summarise(c)
        if n.summary:
            ends = [c.exp_end for c in n.children if c.exp_end and c.status != "CANCELLED"]
            starts = [c.exp_start for c in n.children if c.exp_start and c.status != "CANCELLED"]
            n.exp_start, n.exp_end = (min(starts) if starts else None), (max(ends) if ends else None)
            bad = [c for c in n.children if c.delay]
            if bad:
                n.delay = {"kind": "CHILD", "days": max(c.delay["days"] for c in bad), "label": f"하위 작업 {sum(1 for c in bad)}건 지연"}

    for r in roots:
        summarise(r)
    return Plan(p, today, roots, nodes, deps)


def _flat(roots: list[Node]) -> list[Node]:
    out: list[Node] = []

    def walk(ns: list[Node]) -> None:
        for n in ns:
            out.append(n)
            walk(n.children)

    walk(roots)
    return out


def _variance(n: Node) -> int | None:
    return (n.planned_end - n.baseline_end).days if n.planned_end and n.baseline_end else None


def node_out(n: Node, names: dict[str, str], tasks: dict[str, int]) -> dict:
    it = n.item
    return {
        "id": it.id, "parent_id": it.parent_id, "code": n.code, "depth": n.depth, "seq": it.seq, "title": it.title, "description": it.description,
        "kind": it.kind, "is_summary": n.summary, "phase_id": it.phase_id, "assignee_user_id": it.assignee_user_id,
        "assignee": names.get(it.assignee_user_id or "", None) or it.assignee_name, "assignee_name": it.assignee_name,
        "planned_start": _iso(n.planned_start), "planned_end": _iso(n.planned_end), "actual_start": _iso(n.actual_start), "actual_end": _iso(n.actual_end),
        "baseline_start": _iso(n.baseline_start), "baseline_end": _iso(n.baseline_end), "baseline_variance_days": _variance(n),
        "planned_days": _days(n.planned_start, n.planned_end), "progress": round(n.progress, 1), "status": n.status,
        "status_label": STATUS_LABEL[n.status], "weight": it.weight, "effective_weight": round(n.weight, 2),
        "expected_start": _iso(n.exp_start), "expected_end": _iso(n.exp_end),
        "forecast_slip_days": (n.exp_end - n.planned_end).days if n.exp_end and n.planned_end else None,
        "delay": n.delay, "predecessors": n.preds, "successors": n.succs, "task_count": tasks.get(it.id, 0),
        "updated_at": it.updated_at.isoformat(),
    }


def pending_baseline(db: Session, project_id: str) -> ApprovalRequest | None:
    return db.scalar(select(ApprovalRequest).where(ApprovalRequest.project_id == project_id, ApprovalRequest.kind == APPROVAL_KIND,
                                                   ApprovalRequest.status == "PENDING").order_by(ApprovalRequest.created_at.desc()))


def view(db: Session, project_id: str, today: date | None = None) -> dict:
    plan = build(db, project_id, today)
    flat = _flat(plan.roots)
    uids = {n.item.assignee_user_id for n in flat if n.item.assignee_user_id}
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    ids = [n.item.id for n in flat]
    tasks = dict(db.execute(select(ActionItem.wbs_item_id, func.count()).where(ActionItem.wbs_item_id.in_(ids)).group_by(ActionItem.wbs_item_id)).all()) if ids else {}
    leaves = [n for n in flat if not n.summary]
    work = [n for n in leaves if n.item.kind == "TASK" and n.status != "CANCELLED"]
    total_w = sum(n.weight for n in work)
    ends = [n.planned_end for n in leaves if n.planned_end and n.status != "CANCELLED"]
    fends = [n.exp_end for n in leaves if n.exp_end and n.status != "CANCELLED"]
    starts = [n.planned_start for n in leaves if n.planned_start and n.status != "CANCELLED"]
    p = plan.project
    forecast = max(fends) if fends else None
    soon = plan.today + timedelta(days=14)
    pend = pending_baseline(db, project_id)
    by = lambda k: sum(1 for n in leaves if n.delay and n.delay["kind"] == k)  # noqa: E731
    return {
        "project_id": project_id, "today": plan.today.isoformat(),
        "items": [node_out(n, names, tasks) for n in flat],
        "summary": {
            "items": len(flat), "leaves": len(leaves), "tasks": len(work), "milestones": sum(1 for n in leaves if n.item.kind == "MILESTONE"),
            "done": sum(1 for n in work if n.status == "DONE"), "progress": round(sum(n.progress * n.weight for n in work) / total_w, 1) if total_w else None,
            "overdue": by("OVERDUE"), "behind": by("BEHIND"), "late_start": by("LATE_START"), "chain": by("CHAIN"),
            "planned_start": _iso(min(starts) if starts else None), "planned_end": _iso(max(ends) if ends else None),
            "expected_end": _iso(forecast), "project_end": _iso(p.end_date),
            "project_slip_days": (forecast - p.end_date).days if forecast and p.end_date and forecast > p.end_date else 0,
            "baseline_set": any(n.item.baseline_end for n in leaves),
            "upcoming_milestones": [{"id": n.item.id, "code": n.code, "title": n.item.title, "date": _iso(n.planned_end)} for n in leaves
                                    if n.item.kind == "MILESTONE" and n.status not in CLOSED and n.planned_end and plan.today <= n.planned_end <= soon],
            "pending_baseline": {"id": pend.id, "title": pend.title, "requested_by": pend.requested_by, "created_at": pend.created_at.isoformat(),
                                 "count": len((pend.proposed or {}).get("items", {}))} if pend else None,
        },
        "dependencies": [{"id": d.id, "predecessor_id": d.predecessor_id, "successor_id": d.successor_id, "type": d.dep_type, "lag_days": d.lag_days}
                         for d in plan.deps],
    }


# ---- mutations ------------------------------------------------------------------------------------------


def get_item(db: Session, item_id: str) -> WbsItem:
    it = db.get(WbsItem, item_id)
    if it is None or it.deleted_at is not None:
        raise SIError("WBS 항목을 찾을 수 없습니다.", 404)
    return it


def _children(db: Session, item_id: str) -> list[WbsItem]:
    return list(db.scalars(select(WbsItem).where(WbsItem.parent_id == item_id, WbsItem.deleted_at.is_(None)).order_by(WbsItem.seq, WbsItem.created_at)))


def _has_deps(db: Session, item_id: str) -> bool:
    return db.scalar(select(func.count()).select_from(WbsDependency).where(WbsDependency.deleted_at.is_(None), (WbsDependency.predecessor_id == item_id)
                                                                           | (WbsDependency.successor_id == item_id))) > 0


def _check_parent(db: Session, project_id: str, parent_id: str | None, moving: WbsItem | None = None) -> WbsItem | None:
    if not parent_id:
        return None
    parent = get_item(db, parent_id)
    if parent.project_id != project_id:
        raise SIError("같은 프로젝트의 항목 아래에만 둘 수 있습니다.", 422)
    if parent.kind == "MILESTONE":
        raise SIError("마일스톤 아래에는 하위 작업을 둘 수 없습니다.", 422)
    if _has_deps(db, parent.id):
        raise SIError(f"'{parent.title}'에 선후행 관계가 있어 하위 작업을 만들 수 없습니다. 선후행은 하위 작업 사이에 거세요.", 409)
    if moving is not None:  # not under itself or its own descendants
        cur: WbsItem | None = parent
        while cur is not None:
            if cur.id == moving.id:
                raise SIError("자기 자신이나 하위 항목 아래로 옮길 수 없습니다.", 422)
            cur = db.get(WbsItem, cur.parent_id) if cur.parent_id else None
    return parent


def _normalise(values: dict[str, Any], it: WbsItem | None) -> dict[str, Any]:
    v = dict(values)
    get = lambda k: v[k] if k in v else (getattr(it, k) if it else None)  # noqa: E731
    if "title" in v:
        v["title"] = (v["title"] or "").strip()
        if not v["title"]:
            raise SIError("작업 이름을 입력하세요.", 422)
    if "kind" in v and v["kind"] not in KINDS:
        raise SIError(f"알 수 없는 종류입니다: {v['kind']}", 422)
    if "status" in v and v["status"] not in STATUSES:
        raise SIError(f"알 수 없는 상태입니다: {v['status']}", 422)
    if "progress" in v and (v["progress"] is None or not 0 <= int(v["progress"]) <= 100):
        raise SIError("진행률은 0~100 사이여야 합니다.", 422)
    if "weight" in v and v["weight"] is not None and not 0 < float(v["weight"]) <= 10000:
        raise SIError("가중치는 0보다 크고 10000 이하여야 합니다.", 422)
    if get("kind") == "MILESTONE":  # one date: the milestone day
        day = (v.get("planned_end") or v.get("planned_start")) if ("planned_end" in v or "planned_start" in v) else get("planned_end")
        v["planned_start"] = v["planned_end"] = day
    for a, b, label in (("planned_start", "planned_end", "계획"), ("actual_start", "actual_end", "실적")):
        s, e = get(a), get(b)
        if s and e and s > e:
            raise SIError(f"{label} 시작일이 종료일보다 늦습니다.", 422)
    if v.get("status") == "DONE":
        v["progress"] = 100
    return v


def _check_assignee(db: Session, project_id: str, user_id: str | None) -> None:
    if user_id and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id,
                                                                ProjectMember.left_at.is_(None))):
        raise SIError("담당자는 프로젝트 구성원 중에서 고르세요.", 422)


def _check_phase(db: Session, project_id: str, phase_id: str | None) -> None:
    if phase_id:
        ph = db.get(ProjectPhase, phase_id)
        if ph is None or ph.project_id != project_id or ph.deleted_at is not None:
            raise SIError("단계를 찾을 수 없습니다.", 422)


def create(db: Session, project_id: str, values: dict[str, Any], *, by: str) -> WbsItem:
    if db.get(Project, project_id) is None:
        raise SIError("프로젝트를 찾을 수 없습니다.", 404)
    values = {k: v for k, v in values.items() if k in (*EDIT_FIELDS, "parent_id", "position")}
    parent_id, position = values.pop("parent_id", None), values.pop("position", None)
    _check_parent(db, project_id, parent_id)
    values.setdefault("kind", "TASK")
    values.setdefault("status", "NOT_STARTED")
    values = _normalise(values, None)
    _check_assignee(db, project_id, values.get("assignee_user_id"))
    _check_phase(db, project_id, values.get("phase_id"))
    siblings = list(db.scalars(select(WbsItem).where(WbsItem.project_id == project_id, WbsItem.parent_id.is_(None) if parent_id is None else WbsItem.parent_id == parent_id,
                                                     WbsItem.deleted_at.is_(None)).order_by(WbsItem.seq, WbsItem.created_at)))
    it = WbsItem(project_id=project_id, parent_id=parent_id, created_by=by, **values)
    db.add(it)
    db.flush()
    pos = len(siblings) if position is None else max(0, min(int(position), len(siblings)))
    for i, s in enumerate([*siblings[:pos], it, *siblings[pos:]], start=1):
        s.seq = i
    hist.record(db, project_id=project_id, target_type="WBS", target_id=it.id, field="title", old=None, new=it.title, by=by)
    db.commit()
    return it


def is_summary(db: Session, it: WbsItem) -> bool:
    return bool(_children(db, it.id))


def update(db: Session, it: WbsItem, values: dict[str, Any], *, by: str, source: str = "USER") -> WbsItem:
    values = {k: v for k, v in values.items() if k in EDIT_FIELDS}
    summary = is_summary(db, it)
    if summary and {"progress", "status", "planned_start", "planned_end", "actual_start", "actual_end"} & set(values):
        raise SIError("하위 작업이 있는 요약 작업의 일정·진행률·상태는 하위 작업에서 계산됩니다.", 422)
    if summary and values.get("kind") == "MILESTONE":
        raise SIError("하위 작업이 있는 항목은 마일스톤으로 바꿀 수 없습니다.", 422)
    if values.get("kind") == "MILESTONE" and it.kind != "MILESTONE" and "planned_end" not in values and "planned_start" not in values:
        values["planned_end"] = it.planned_end or it.planned_start
    values = _normalise(values, it)
    if "assignee_user_id" in values:
        _check_assignee(db, it.project_id, values["assignee_user_id"])
    if "phase_id" in values:
        _check_phase(db, it.project_id, values["phase_id"])
    hist.record_changes(db, it, values, project_id=it.project_id, target_type="WBS", by=by, source=source)
    db.commit()
    return it


def delete(db: Session, it: WbsItem, *, by: str) -> None:
    if _children(db, it.id):
        raise SIError("하위 작업이 있는 항목은 지울 수 없습니다. 하위 작업을 먼저 옮기거나 지우세요.", 409)
    now = utcnow()
    for d in db.scalars(select(WbsDependency).where(WbsDependency.deleted_at.is_(None), (WbsDependency.predecessor_id == it.id) | (WbsDependency.successor_id == it.id))):
        d.deleted_at = now
    for a in db.scalars(select(ActionItem).where(ActionItem.wbs_item_id == it.id)):
        db.add(ActionItemHistory(action_item_id=a.id, project_id=it.project_id, field="wbs_item_id", old_value=it.id, new_value=None, changed_by=by,
                                 source="WBS", evidence=f"WBS 항목 '{it.title}' 삭제"))
        a.wbs_item_id = None
    hist.record(db, project_id=it.project_id, target_type="WBS", target_id=it.id, field="deleted_at", old=None, new=now, by=by)
    it.deleted_at = now
    db.commit()


def move(db: Session, it: WbsItem, *, parent_id: str | None, position: int | None, by: str) -> WbsItem:
    _check_parent(db, it.project_id, parent_id, moving=it)
    old_parent = it.parent_id

    def siblings(pid: str | None) -> list[WbsItem]:
        q = select(WbsItem).where(WbsItem.project_id == it.project_id, WbsItem.deleted_at.is_(None), WbsItem.id != it.id)
        q = q.where(WbsItem.parent_id.is_(None)) if pid is None else q.where(WbsItem.parent_id == pid)
        return list(db.scalars(q.order_by(WbsItem.seq, WbsItem.created_at)))

    new_sibs = siblings(parent_id)
    pos = len(new_sibs) if position is None else max(0, min(int(position), len(new_sibs)))
    if old_parent != parent_id:
        hist.record(db, project_id=it.project_id, target_type="WBS", target_id=it.id, field="parent_id", old=old_parent, new=parent_id, by=by)
        for i, s in enumerate(siblings(old_parent), start=1):
            s.seq = i
    it.parent_id = parent_id
    for i, s in enumerate([*new_sibs[:pos], it, *new_sibs[pos:]], start=1):
        s.seq = i
    db.commit()
    return it


# ---- dependencies -----------------------------------------------------------------------------------------


def _reaches(edges: dict[str, list[str]], start: str, goal: str) -> bool:
    stack, seen = [start], {start}
    while stack:
        n = stack.pop()
        if n == goal:
            return True
        for m in edges.get(n, []):
            if m not in seen:
                seen.add(m)
                stack.append(m)
    return False


def add_dependency(db: Session, project_id: str, *, predecessor_id: str, successor_id: str, dep_type: str, lag_days: int, by: str) -> WbsDependency:
    if dep_type not in DEP_TYPES:
        raise SIError(f"알 수 없는 관계 종류입니다: {dep_type}", 422)
    if not -MAX_LAG <= int(lag_days) <= MAX_LAG:
        raise SIError(f"지연 일수는 -{MAX_LAG}~{MAX_LAG}일이어야 합니다.", 422)
    if predecessor_id == successor_id:
        raise SIError("같은 작업끼리는 선후행을 걸 수 없습니다.", 422)
    pr, su = get_item(db, predecessor_id), get_item(db, successor_id)
    if pr.project_id != project_id or su.project_id != project_id:
        raise SIError("같은 프로젝트의 작업끼리만 선후행을 걸 수 있습니다.", 422)
    if _children(db, pr.id) or _children(db, su.id):
        raise SIError("선후행은 하위 작업이 없는 작업·마일스톤 사이에만 걸 수 있습니다.", 422)
    active = _deps(db, project_id)
    if any(d.predecessor_id == pr.id and d.successor_id == su.id for d in active):
        raise SIError("이미 같은 선후행이 있습니다.", 409)
    edges: dict[str, list[str]] = defaultdict(list)
    for d in active:
        edges[d.predecessor_id].append(d.successor_id)
    if _reaches(edges, su.id, pr.id):
        raise SIError("이 선후행을 추가하면 순환이 생깁니다.", 422)
    row = db.scalar(select(WbsDependency).where(WbsDependency.predecessor_id == pr.id, WbsDependency.successor_id == su.id))
    if row is None:
        row = WbsDependency(project_id=project_id, predecessor_id=pr.id, successor_id=su.id, dep_type=dep_type, lag_days=int(lag_days), created_by=by)
        db.add(row)
    else:  # revive the soft-deleted row (unique key)
        row.deleted_at, row.dep_type, row.lag_days, row.created_by, row.created_at = None, dep_type, int(lag_days), by, utcnow()
    db.flush()
    hist.record(db, project_id=project_id, target_type="WBS", target_id=su.id, field="predecessor", old=None, new=f"{pr.title} ({dep_type}{lag_days:+d})", by=by)
    db.commit()
    return row


def delete_dependency(db: Session, dep_id: str, *, by: str) -> WbsDependency:
    d = db.get(WbsDependency, dep_id)
    if d is None or d.deleted_at is not None:
        raise SIError("선후행을 찾을 수 없습니다.", 404)
    pr = db.get(WbsItem, d.predecessor_id)
    hist.record(db, project_id=d.project_id, target_type="WBS", target_id=d.successor_id, field="predecessor", old=pr.title if pr else d.predecessor_id, new=None, by=by)
    d.deleted_at = utcnow()
    db.commit()
    return d


# ---- meeting tasks ----------------------------------------------------------------------------------------


def _task_in_project(db: Session, task_id: str, project_id: str) -> ActionItem:
    a = db.get(ActionItem, task_id)
    m = db.get(Meeting, a.meeting_id) if a else None
    if a is None or m is None or m.project_id != project_id:
        raise SIError("이 프로젝트의 회의 업무가 아닙니다.", 422)
    return a


def link_task(db: Session, it: WbsItem, task_id: str, *, by: str) -> ActionItem:
    if _children(db, it.id):
        raise SIError("회의 업무는 하위 작업이 없는 작업에만 연결할 수 있습니다.", 422)
    a = _task_in_project(db, task_id, it.project_id)
    if a.wbs_item_id == it.id:
        raise SIError("이미 이 작업에 연결된 업무입니다.", 409)
    db.add(ActionItemHistory(action_item_id=a.id, project_id=it.project_id, field="wbs_item_id", old_value=a.wbs_item_id, new_value=it.id, changed_by=by,
                             source="WBS", evidence=f"WBS '{it.title}'에 연결"))
    a.wbs_item_id = it.id
    db.commit()
    return a


def unlink_task(db: Session, it: WbsItem, task_id: str, *, by: str) -> ActionItem:
    a = _task_in_project(db, task_id, it.project_id)
    if a.wbs_item_id != it.id:
        raise SIError("이 작업에 연결된 업무가 아닙니다.", 404)
    db.add(ActionItemHistory(action_item_id=a.id, project_id=it.project_id, field="wbs_item_id", old_value=it.id, new_value=None, changed_by=by,
                             source="WBS", evidence=f"WBS '{it.title}' 연결 해제"))
    a.wbs_item_id = None
    db.commit()
    return a


def linked_tasks(db: Session, it: WbsItem) -> list[dict]:
    rows = db.execute(select(ActionItem, Meeting).join(Meeting, Meeting.id == ActionItem.meeting_id).where(ActionItem.wbs_item_id == it.id)
                      .order_by(Meeting.meeting_date, ActionItem.position)).all()
    return [{"id": a.id, "task": a.task, "assignee": a.assignee, "status": a.status, "due_date": _iso(a.due_date), "deadline": a.deadline,
             "meeting_id": m.id, "meeting_title": m.title, "meeting_date": _iso(m.meeting_date)} for a, m in rows]


# ---- baseline ---------------------------------------------------------------------------------------------


def _baseline_diff(db: Session, project_id: str) -> dict[str, dict]:
    """Leaves whose planned dates differ from their baseline (or have no baseline yet)."""
    plan = build(db, project_id)
    out = {}
    for n in plan.nodes.values():
        it = n.item
        if n.summary or it.status == "CANCELLED" or not (it.planned_start or it.planned_end):
            continue
        if (it.baseline_start, it.baseline_end) != (it.planned_start, it.planned_end):
            out[it.id] = {"code": n.code, "title": it.title, "old_start": _iso(it.baseline_start), "old_end": _iso(it.baseline_end),
                          "start": _iso(it.planned_start), "end": _iso(it.planned_end)}
    return out


def _fingerprint(db: Session, req: ApprovalRequest) -> Any:
    ids = sorted((req.proposed or {}).get("items", {}))
    rows = {it.id: it for it in db.scalars(select(WbsItem).where(WbsItem.id.in_(ids)))} if ids else {}
    return [(i, _iso(rows[i].planned_start) if i in rows else None, _iso(rows[i].planned_end) if i in rows else None,
             _iso(rows[i].baseline_start) if i in rows else None, _iso(rows[i].baseline_end) if i in rows else None,
             bool(rows[i].deleted_at) if i in rows else True) for i in ids]


def _apply(db: Session, req: ApprovalRequest, edits: dict | None) -> None:
    from app.core.approvals import ApprovalError  # noqa: PLC0415

    if edits:
        raise ApprovalError("기준 일정 변경은 내용을 고쳐 승인할 수 없습니다. 거절한 뒤 계획을 고쳐 다시 요청하세요.", 422)
    for iid, v in (req.proposed or {}).get("items", {}).items():
        it = db.get(WbsItem, iid)
        if it is None or it.deleted_at is not None:
            continue
        values = {"baseline_start": date.fromisoformat(v["start"]) if v["start"] else None, "baseline_end": date.fromisoformat(v["end"]) if v["end"] else None}
        hist.record_changes(db, it, values, project_id=it.project_id, target_type="WBS", by=req.requested_by, source="APPROVAL")


def register_approval() -> None:
    from app.core import approvals  # noqa: PLC0415

    approvals.register(APPROVAL_KIND, approvals.Handler(apply=_apply, fingerprint=_fingerprint, permission="wbs.baseline"))


def set_or_request_baseline(db: Session, project_id: str, *, by: str, direct_allowed: bool) -> dict:
    """No baseline yet → set it now (needs a PM: direct_allowed). Baseline exists → an approval request for the differences."""
    from app.core import approvals  # noqa: PLC0415

    diff = _baseline_diff(db, project_id)
    if not diff:
        raise SIError("기준 일정과 다른 계획이 없습니다.", 409)
    has_baseline = db.scalar(select(func.count()).select_from(WbsItem).where(WbsItem.project_id == project_id, WbsItem.deleted_at.is_(None),
                                                                            WbsItem.baseline_end.is_not(None))) > 0
    if not has_baseline:
        if not direct_allowed:
            raise SIError("처음 기준 일정은 프로젝트 PM이 정할 수 있습니다.", 403)
        for iid, v in diff.items():
            it = db.get(WbsItem, iid)
            hist.record_changes(db, it, {"baseline_start": it.planned_start, "baseline_end": it.planned_end}, project_id=project_id, target_type="WBS",
                                by=by, source="BASELINE")
        db.commit()
        return {"mode": "SET", "count": len(diff)}
    if pending_baseline(db, project_id):
        raise SIError("승인을 기다리는 기준 일정 변경 요청이 이미 있습니다.", 409)
    req = approvals.create(db, APPROVAL_KIND, title=f"기준 일정 변경 {len(diff)}건", proposed={"items": diff}, project_id=project_id, target_type="project",
                           target_id=project_id, requested_by=by, evidence={"reason": "계획 일정이 기준 일정과 다릅니다."})
    return {"mode": "REQUESTED", "count": len(diff), "approval_id": req.id}


# ---- risk / portfolio hooks -------------------------------------------------------------------------------


def overdue_leaves(db: Session, project_id: str, today: date) -> list[tuple[Node, int]]:
    plan = build(db, project_id, today)
    return [(n, n.delay["days"]) for n in plan.nodes.values() if not n.summary and n.delay and n.delay["kind"] == "OVERDUE"]


def state_key(db: Session, project_id: str) -> str:
    """Changes whenever the WBS or its dependencies change (risk cache key)."""
    n, latest = db.execute(select(func.count(), func.max(WbsItem.updated_at)).where(WbsItem.project_id == project_id)).one()
    dn, dlatest, ddel = db.execute(select(func.count(), func.max(WbsDependency.created_at), func.max(WbsDependency.deleted_at))
                                   .where(WbsDependency.project_id == project_id)).one()
    return f"{n}:{latest.isoformat() if latest else '-'}:{dn}:{dlatest.isoformat() if dlatest else '-'}:{ddel.isoformat() if ddel else '-'}"


def portfolio_summary(db: Session, project_id: str, today: date) -> dict | None:
    v = view(db, project_id, today)
    s = v["summary"]
    if not s["items"]:
        return None
    return {k: s[k] for k in ("progress", "tasks", "done", "overdue", "behind", "chain", "expected_end", "project_slip_days", "baseline_set")}
