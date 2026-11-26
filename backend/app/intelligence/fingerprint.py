"""A project's data fingerprint: changes whenever anything an analysis reads changes (or the day changes,
because 'overdue' depends on today). Cheap: one count + latest timestamp per source table."""

from __future__ import annotations

import hashlib
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ActionItem,
    ActionItemHistory,
    ContinuityFinding,
    KnowledgeDocument,
    Meeting,
    MeetingMinutes,
    Project,
    ProjectDecision,
    ProjectIssue,
    ProjectMemory,
)


def project_fingerprint(db: Session, project_id: str, today: date | None = None) -> str:
    today = today or date.today()
    meeting_ids = select(Meeting.id).where(Meeting.project_id == project_id).scalar_subquery()
    parts: list[object] = [today.isoformat()]
    p = db.get(Project, project_id)
    parts.append(p.updated_at.isoformat() if p and p.updated_at else "-")
    probes = [
        select(func.count(), func.max(Meeting.updated_at)).where(Meeting.project_id == project_id),
        select(func.count(), func.max(MeetingMinutes.updated_at)).where(MeetingMinutes.meeting_id.in_(meeting_ids)),
        select(func.count(), func.max(ActionItem.updated_at)).where(ActionItem.meeting_id.in_(meeting_ids)),
        select(func.count(), func.max(ActionItemHistory.created_at)).where(ActionItemHistory.project_id == project_id),
        select(func.count(), func.max(ProjectDecision.updated_at)).where(ProjectDecision.project_id == project_id),
        select(func.count(), func.max(ProjectIssue.updated_at)).where(ProjectIssue.project_id == project_id),
        select(func.count(), func.max(ProjectMemory.updated_at)).where(ProjectMemory.project_id == project_id),
        select(func.count(), func.max(KnowledgeDocument.indexed_at)).where(KnowledgeDocument.project_id == project_id),
        select(func.count(), func.max(ContinuityFinding.updated_at)).where(ContinuityFinding.project_id == project_id),
    ]
    for q in probes:
        n, latest = db.execute(q).one()
        parts.append(f"{n}:{latest.isoformat() if latest else '-'}")
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
