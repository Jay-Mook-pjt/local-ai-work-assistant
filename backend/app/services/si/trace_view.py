"""SI-G: the traceability engine's read side (design docs/SI-B-design.md §5, §7 SI-G).

* graph(): objects reachable from one object within N steps (stored + derived links, both directions).
* matrix(): requirement × {source meetings, design deliverables, development (WBS / tasks / other deliverables),
  tests, change requests} from CONFIRMED stored links, with coverage figures and the gaps a PM should look at:
  approved requirements nothing implements, work and design documents that implement no requirement.
* proposals(): AI / rule links waiting for a decision, with readable labels.
Only CONFIRMED links count in figures; proposals are shown apart. Nothing here writes.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Deliverable, DeliverableType, Requirement, TraceabilityLink, WbsItem
from app.services.si import SIError, trace

MAX_DEPTH = 3
MAX_NODES = 150
DESIGN_PHASES = ("분석", "설계")
NOT_DESIGN = ("REQUIREMENTS_SPEC",)  # the requirements document itself, not a design of them
TEST_PHASES = ("테스트",)
COUNTED = ("APPROVED", "IN_PROGRESS", "IMPLEMENTED", "VERIFIED")  # requirements that must be traceable to work
REQ_SKIPPED = ("REJECTED", "DEFERRED")


def _key(t: str, i: str) -> str:
    return f"{t}:{i}"


def graph(db: Session, project_id: str, type_: str, oid: str, *, depth: int = 2, include_proposed: bool = False) -> dict:
    depth = max(1, min(int(depth), MAX_DEPTH))
    start = trace.resolve(db, type_, oid) if type_ in trace.RESOLVERS else None
    if start is None or start.project_id != project_id:
        raise SIError("대상을 찾을 수 없습니다.", 404)
    nodes: dict[str, dict] = {_key(start.type, start.id): {**trace._obj_out(start), "key": _key(start.type, start.id), "depth": 0}}  # noqa: SLF001
    edges: dict[tuple[str, str, str], dict] = {}
    frontier = [start]
    truncated = False
    for d in range(1, depth + 1):
        nxt = []
        for o in frontier:
            for link in trace.links_of(db, project_id, o.type, o.id, include_proposed=include_proposed)["links"]:
                other = link["other"]
                ok = _key(other["type"], other["id"])
                me = _key(o.type, o.id)
                src, tgt = (me, ok) if link["direction"] == "out" else (ok, me)
                ek = (src, tgt, link["relation"]) if link["relation"] != "RELATED_TO" else (min(src, tgt), max(src, tgt), "RELATED_TO")
                if ek not in edges:
                    edges[ek] = {"source": ek[0], "target": ek[1], "relation": link["relation"], "relation_label": link["relation_label"],
                                 "origin": link["origin"], "approval_status": link["approval_status"], "link_id": link["id"]}
                if ok not in nodes:
                    if len(nodes) >= MAX_NODES:
                        truncated = True
                        edges.pop(ek, None)
                        continue
                    nodes[ok] = {**other, "key": ok, "depth": d}
                    obj = trace.resolve(db, other["type"], other["id"])
                    if obj is not None:
                        nxt.append(obj)
        frontier = nxt
    return {"root": _key(start.type, start.id), "depth": depth, "nodes": list(nodes.values()), "edges": list(edges.values()), "truncated": truncated}


# ---- matrix -------------------------------------------------------------------------------------------------


def _deliverable_stage(db: Session, project_id: str) -> dict[str, str]:
    """deliverable id → 'design' | 'test' | 'other' by its type's usual phase."""
    rows = db.execute(select(Deliverable.id, DeliverableType.default_phase, DeliverableType.code).join(DeliverableType, DeliverableType.id == Deliverable.type_id)
                      .where(Deliverable.project_id == project_id, Deliverable.deleted_at.is_(None))).all()
    return {i: ("design" if p in DESIGN_PHASES and c not in NOT_DESIGN else "test" if p in TEST_PHASES else "other") for i, p, c in rows}


def matrix(db: Session, project_id: str) -> dict:
    reqs = list(db.scalars(select(Requirement).where(Requirement.project_id == project_id, Requirement.deleted_at.is_(None)).order_by(Requirement.req_no)))
    links = list(db.scalars(select(TraceabilityLink).where(TraceabilityLink.project_id == project_id, TraceabilityLink.deleted_at.is_(None),
                                                           TraceabilityLink.approval_status == "CONFIRMED")))
    stage = _deliverable_stage(db, project_id)
    req_ids = {r.id for r in reqs}
    cells: dict[str, dict[str, list[dict]]] = {r.id: defaultdict(list) for r in reqs}
    implements_any: set[tuple[str, str]] = set()  # (type, id) of objects that implement some requirement
    label_cache: dict[tuple[str, str], dict | None] = {}

    def obj(t: str, i: str) -> dict | None:
        if (t, i) not in label_cache:
            o = trace.resolve(db, t, i) if t in trace.RESOLVERS else None
            label_cache[(t, i)] = trace._obj_out(o) if o is not None and o.project_id == project_id else None  # noqa: SLF001
        return label_cache[(t, i)]

    for lk in links:
        if lk.source_type == lk.target_type == "REQUIREMENT":  # requirement ↔ requirement: shown on both rows
            for rid, oi in ((lk.source_id, lk.target_id), (lk.target_id, lk.source_id)):
                if rid in req_ids and (o := obj("REQUIREMENT", oi)) is not None:
                    cells[rid]["related"].append({**o, "relation": lk.relation_type, "relation_label": trace.RELATION_LABEL[lk.relation_type]})
            continue
        # requirement as target: X IMPLEMENTS / VALIDATES / … REQUIREMENT
        if lk.target_type == "REQUIREMENT" and lk.target_id in req_ids:
            rid, ot, oi, rel = lk.target_id, lk.source_type, lk.source_id, lk.relation_type
        elif lk.source_type == "REQUIREMENT" and lk.source_id in req_ids:
            rid, ot, oi, rel = lk.source_id, lk.target_type, lk.target_id, lk.relation_type
        else:
            continue
        o = obj(ot, oi)
        if o is None:
            continue
        col = None
        if rel in ("DERIVED_FROM", "DISCUSSED_IN", "APPROVED_BY") and ot in ("MEETING", "DECISION"):
            col = "source"
        elif rel == "CHANGED_BY" and ot == "CHANGE_REQUEST":
            col = "change"
        elif rel == "VALIDATES" or ot in ("TEST_CASE", "TEST_RESULT"):
            col = "test"
        elif rel in ("IMPLEMENTS", "EVIDENCED_BY") and ot == "DELIVERABLE":
            col = {"design": "design", "test": "test"}.get(stage.get(oi, "other"), "development")
        elif rel == "IMPLEMENTS" and ot in ("WBS", "TASK"):
            col = "development"
        elif rel in ("DEPENDS_ON", "RELATED_TO", "DERIVED_FROM") and ot == "REQUIREMENT":
            col = "related"
        if col is None:
            continue
        if rel == "IMPLEMENTS":
            implements_any.add((ot, oi))
        cells[rid][col].append({**o, "relation": rel, "relation_label": trace.RELATION_LABEL[rel]})
    from app.services.si import quality  # noqa: PLC0415

    tests = quality.requirement_tests(db, project_id)
    rows = []
    for r in reqs:
        c = cells[r.id]
        t = tests.get(r.id)
        rows.append({"id": r.id, "req_code": r.req_code, "title": r.title, "status": r.status, "priority": r.priority,
                     "cells": {k: c.get(k, []) for k in ("source", "design", "development", "test", "change", "related")},
                     "counted": r.status in COUNTED, "test_state": t["state"] if t else "NO_TEST",
                     "test_state_label": t["state_label"] if t else quality.REQ_STATE_LABEL["NO_TEST"]})
    counted = [x for x in rows if x["counted"]]
    with_dev = [x for x in counted if x["cells"]["development"]]
    with_design = [x for x in counted if x["cells"]["design"]]
    with_source = [x for x in rows if x["status"] not in REQ_SKIPPED and x["cells"]["source"]]
    with_test = [x for x in counted if x["test_state"] != "NO_TEST"]
    test_passed = [x for x in counted if x["test_state"] == "PASS"]
    # work and design documents that implement nothing
    leaves = db.execute(select(WbsItem.id, WbsItem.title, WbsItem.parent_id).where(WbsItem.project_id == project_id, WbsItem.deleted_at.is_(None),
                                                                                  WbsItem.kind == "TASK", WbsItem.status != "CANCELLED")).all()
    parents = {p for _, _, p in leaves if p}
    orphan_wbs = [{"id": i, "label": t} for i, t, _ in leaves if i not in parents and ("WBS", i) not in implements_any]
    orphan_design = []
    for did, st in stage.items():
        if st == "design" and ("DELIVERABLE", did) not in implements_any:
            o = obj("DELIVERABLE", did)
            if o:
                orphan_design.append({"id": did, "label": o["label"]})
    pct = lambda a, b: round(len(a) / len(b), 3) if b else None  # noqa: E731
    return {
        "rows": rows,
        "columns": [{"key": "source", "label": "근거 회의·결정"}, {"key": "design", "label": "설계 산출물"}, {"key": "development", "label": "개발 (WBS·업무·산출물)"},
                    {"key": "test", "label": "테스트"}, {"key": "change", "label": "변경 요청"}, {"key": "related", "label": "관련 요구사항"}],
        "test_available": "TEST_CASE" in trace.RESOLVERS,
        "summary": {
            "requirements": len(rows), "counted": len(counted),
            "with_development": len(with_dev), "development_rate": pct(with_dev, counted),
            "with_design": len(with_design), "design_rate": pct(with_design, counted),
            "with_source": len(with_source), "source_rate": pct(with_source, [x for x in rows if x["status"] not in REQ_SKIPPED]),
            "with_test": len(with_test), "test_rate": pct(with_test, counted), "test_passed": len(test_passed), "test_pass_rate": pct(test_passed, counted),
        },
        "gaps": {
            "no_development": [{"id": x["id"], "label": f"{x['req_code']} {x['title']}", "status": x["status"]} for x in counted if not x["cells"]["development"]],
            "orphan_wbs": orphan_wbs,
            "orphan_design": orphan_design,
        },
        "note": "확정된 연결만 셉니다. 승인 이후 상태(승인·진행 중·구현 완료·검증 완료)의 요구사항이 구현·설계 비율의 대상입니다.",
    }


def proposals(db: Session, project_id: str) -> list[dict]:
    out = []
    for lk in trace.list_links(db, project_id, status="PROPOSED"):
        s = trace.resolve(db, lk.source_type, lk.source_id) if lk.source_type in trace.RESOLVERS else None
        t = trace.resolve(db, lk.target_type, lk.target_id) if lk.target_type in trace.RESOLVERS else None
        out.append(trace.link_out(lk) | {"relation_label": trace.RELATION_LABEL[lk.relation_type],
                                         "source": trace._obj_out(s) if s else None, "target": trace._obj_out(t) if t else None,  # noqa: SLF001
                                         "valid": bool(s and t and s.project_id == project_id and t.project_id == project_id)})
    return out


def coverage(db: Session, project_id: str) -> dict:
    """For the portfolio: approved requirements traced to work, and the open proposals."""
    m = matrix(db, project_id)
    s = m["summary"]
    return {"requirements": s["requirements"], "counted": s["counted"], "development_rate": s["development_rate"],
            "no_development": len(m["gaps"]["no_development"]), "proposed_links": len(trace.list_links(db, project_id, status="PROPOSED"))}
