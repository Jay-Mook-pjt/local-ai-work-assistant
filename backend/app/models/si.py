"""SI-C: organisations, project organisation (members · phases), traceability links and the
common change history of the SI modules. Imported at the end of app.models so create_all sees it.

Design: docs/SI-B-design.md §2-2, §2-7, §5. New tables only; the columns added to users/projects
are nullable and live on those models in app.models.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models import UTCDateTime, new_id, utcnow


class Organization(Base):
    """Organisation / department (tree via parent_id)."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ProjectMember(Base):
    """A user's role IN a project — the basis of project-level permissions. Leaving sets left_at (row kept)."""

    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_member"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_role: Mapped[str] = mapped_column(String(20))  # PM | PL | DEVELOPER | MEMBER | TESTER
    responsibility: Mapped[str | None] = mapped_column(Text, nullable=True)
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    left_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ProjectPhase(Base):
    __tablename__ = "project_phases"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    seq: Mapped[int] = mapped_column(Integer, default=0)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PLANNED")  # PLANNED | IN_PROGRESS | DONE
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class TraceabilityLink(Base):
    """A stored link between two objects of ONE project (design §5). RELATED_TO is stored in a canonical
    order. AI/rule links start PROPOSED and count only once a user confirms them."""

    __tablename__ = "traceability_links"
    __table_args__ = (
        UniqueConstraint("project_id", "source_type", "source_id", "target_type", "target_id", "relation_type", name="uq_trace_link"),
        Index("ix_trace_source", "source_type", "source_id"),
        Index("ix_trace_target", "target_type", "target_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[str] = mapped_column(String(32))
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[str] = mapped_column(String(32))
    relation_type: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(50))
    evidence_reference: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    approval_status: Mapped[str] = mapped_column(String(20), default="CONFIRMED")  # CONFIRMED | PROPOSED | REJECTED
    origin: Mapped[str] = mapped_column(String(10), default="USER")  # USER | AI | RULE
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class EntityHistory(Base):
    """Field-level change history of the SI objects (action items keep action_item_history)."""

    __tablename__ = "entity_history"
    __table_args__ = (Index("ix_entity_history_target", "target_type", "target_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[str] = mapped_column(String(32))
    field: Mapped[str] = mapped_column(String(50))
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_by: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(20), default="USER")  # USER | APPROVAL | CHANGE_REQUEST | SYSTEM | MIGRATION
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class WbsItem(Base):
    """SI-D: one WBS node. A node with children is a summary task: its dates, progress and status are
    computed from the children (its own stored values are kept but not used). Soft delete only."""

    __tablename__ = "wbs_items"
    __table_args__ = (Index("ix_wbs_parent", "project_id", "parent_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("wbs_items.id", ondelete="CASCADE"), nullable=True)  # hard delete only with the project
    phase_id: Mapped[str | None] = mapped_column(ForeignKey("project_phases.id", ondelete="SET NULL"), nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)  # order among siblings
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    kind: Mapped[str] = mapped_column(String(10), default="TASK")  # TASK | MILESTONE
    assignee_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assignee_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    baseline_start: Mapped[date | None] = mapped_column(Date, nullable=True)  # changes only through an approved baseline
    baseline_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0..100, entered on leaf tasks only
    status: Mapped[str] = mapped_column(String(20), default="NOT_STARTED")  # NOT_STARTED | IN_PROGRESS | DONE | ON_HOLD | CANCELLED
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)  # progress roll-up weight (default: planned days)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class WbsDependency(Base):
    """predecessor → successor (FS/SS/FF/SF + lag days). Same project only, no cycles (checked in the service)."""

    __tablename__ = "wbs_dependencies"
    __table_args__ = (UniqueConstraint("predecessor_id", "successor_id", name="uq_wbs_dependency"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    predecessor_id: Mapped[str] = mapped_column(ForeignKey("wbs_items.id", ondelete="CASCADE"), index=True)
    successor_id: Mapped[str] = mapped_column(ForeignKey("wbs_items.id", ondelete="CASCADE"), index=True)
    dep_type: Mapped[str] = mapped_column(String(2), default="FS")
    lag_days: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class Requirement(Base):
    """SI-E: a customer requirement. Content is edited freely until it is approved; each approval stores the
    approved content as a version (requirement_versions). Changing approved content opens the next version
    (back to REVIEW). Soft delete only (DRAFT / REJECTED)."""

    __tablename__ = "requirements"
    __table_args__ = (UniqueConstraint("project_id", "req_no", name="uq_requirement_no"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    req_no: Mapped[int] = mapped_column(Integer)
    req_code: Mapped[str] = mapped_column(String(20))  # REQ-001, never changed
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(20), default="FUNCTIONAL")
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    owner_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    change_request_id: Mapped[str | None] = mapped_column(ForeignKey("change_requests.id", ondelete="SET NULL"), nullable=True)  # why the working version was opened
    source: Mapped[str] = mapped_column(String(20), default="MANUAL")  # MANUAL | MEETING | DOCUMENT | CHANGE_REQUEST
    source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    approval_request_id: Mapped[str | None] = mapped_column(ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class RequirementVersion(Base):
    """The content of a requirement as it was APPROVED (one row per approved version, never changed)."""

    __tablename__ = "requirement_versions"
    __table_args__ = (UniqueConstraint("requirement_id", "version", name="uq_requirement_version"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    change_request_id: Mapped[str | None] = mapped_column(ForeignKey("change_requests.id", ondelete="SET NULL"), nullable=True)
    approved_by: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ChangeRequest(Base):
    __tablename__ = "change_requests"
    __table_args__ = (UniqueConstraint("project_id", "cr_no", name="uq_change_request_no"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    cr_no: Mapped[int] = mapped_column(Integer)
    cr_code: Mapped[str] = mapped_column(String(20))  # CR-001
    title: Mapped[str] = mapped_column(String(300))
    cr_type: Mapped[str] = mapped_column(String(20), default="SCOPE_CHANGE")
    reason: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    before_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    requester_name: Mapped[str] = mapped_column(String(200), default="")
    requested_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    requested_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    estimated_days: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the requester's / PM's estimate of extra work days
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", index=True)
    approval_request_id: Mapped[str | None] = mapped_column(ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="MANUAL")
    source_ref: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    analyzed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ChangeImpact(Base):
    """One object a change request may affect. USER rows are the user's own (confirmed); RULE (traceability
    walk) and, from SI-H, AI rows are PROPOSED until a PM/PL confirms or dismisses them."""

    __tablename__ = "change_impacts"
    __table_args__ = (UniqueConstraint("change_request_id", "target_type", "target_id", name="uq_change_impact"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    change_request_id: Mapped[str] = mapped_column(ForeignKey("change_requests.id", ondelete="CASCADE"), index=True)
    target_type: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[str] = mapped_column(String(32))
    impact_kind: Mapped[str] = mapped_column(String(20))  # MODIFY | ADD | REMOVE | RETEST | RESCHEDULE | REVIEW
    description: Mapped[str] = mapped_column(Text, default="")
    origin: Mapped[str] = mapped_column(String(10))  # USER | RULE | AI
    depth: Mapped[int] = mapped_column(Integer, default=0)  # 0 = named by the user
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PROPOSED")  # PROPOSED | CONFIRMED | DISMISSED | SUPERSEDED
    confirmed_by: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class DeliverableType(Base):
    """SI-F: kind of deliverable (요구사항 정의서 …). project_id NULL = common type (seeded by migration 0005)."""

    __tablename__ = "deliverable_types"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(100))
    default_phase: Mapped[str | None] = mapped_column(String(100), nullable=True)  # phase NAME it usually belongs to (착수, 분석 …)
    required_default: Mapped[bool] = mapped_column(Boolean, default=False)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Deliverable(Base):
    """A deliverable to write, review, approve and submit. Its files are knowledge documents (versions)."""

    __tablename__ = "deliverables"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    type_id: Mapped[str] = mapped_column(ForeignKey("deliverable_types.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    phase_id: Mapped[str | None] = mapped_column(ForeignKey("project_phases.id", ondelete="SET NULL"), nullable=True)
    author_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewer_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approver_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approver_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PLANNED", index=True)  # PLANNED | WRITING | REVIEW | APPROVED | SUBMITTED | REJECTED
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    current_version: Mapped[int] = mapped_column(Integer, default=0)  # 0 = no file yet
    submitted_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    submitted_to: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approval_request_id: Mapped[str | None] = mapped_column(ForeignKey("approval_requests.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class DeliverableVersion(Base):
    """One file version of a deliverable (the file itself is a knowledge document: stored, indexed, searchable)."""

    __tablename__ = "deliverable_versions"
    __table_args__ = (UniqueConstraint("deliverable_id", "version", name="uq_deliverable_version"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    deliverable_id: Mapped[str] = mapped_column(ForeignKey("deliverables.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    knowledge_document_id: Mapped[str] = mapped_column(ForeignKey("knowledge_documents.id", ondelete="RESTRICT"), index=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class TestCase(Base):
    """SI-I: a test case (TC-001 …). The requirements it checks are VALIDATES links (traceability_links), not columns."""

    __tablename__ = "test_cases"
    __table_args__ = (UniqueConstraint("project_id", "tc_no", name="uq_test_case_no"),)
    __test__ = False  # not a pytest class

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    tc_no: Mapped[int] = mapped_column(Integer)
    tc_code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    precondition: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    expected: Mapped[str] = mapped_column(Text, default="")
    test_level: Mapped[str] = mapped_column(String(20), default="SYSTEM")  # UNIT | INTEGRATION | SYSTEM | UAT
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")  # HIGH | MEDIUM | LOW
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    owner_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE")  # ACTIVE | DEPRECATED
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class TestRun(Base):
    """A test round (통합테스트 1차 …): which cases are run, by whom, when."""

    __tablename__ = "test_runs"
    __test__ = False

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    test_level: Mapped[str] = mapped_column(String(20), default="SYSTEM")
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PLANNED")  # PLANNED | IN_PROGRESS | DONE
    owner_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    owner_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class TestResult(Base):
    """One execution of a case in a run. Re-running adds attempt+1 (earlier attempts are kept); the latest attempt
    is the run's result for that case. A NOT_RUN row is the plan entry made when the case is added to the run."""

    __tablename__ = "test_results"
    __table_args__ = (UniqueConstraint("test_run_id", "test_case_id", "attempt", name="uq_test_result_attempt"),)
    __test__ = False

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    test_run_id: Mapped[str] = mapped_column(ForeignKey("test_runs.id", ondelete="CASCADE"), index=True)
    test_case_id: Mapped[str] = mapped_column(ForeignKey("test_cases.id", ondelete="RESTRICT"), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    result: Mapped[str] = mapped_column(String(10), default="NOT_RUN")  # PASS | FAIL | BLOCKED | NOT_RUN
    executed_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    executed_by_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_document_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_documents.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Defect(Base):
    """A product defect found in testing (DF-001 …) — separate from project issues (operational problems)."""

    __tablename__ = "defects"
    __table_args__ = (UniqueConstraint("project_id", "df_no", name="uq_defect_no"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), index=True)
    df_no: Mapped[int] = mapped_column(Integer)
    df_code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    steps_to_reproduce: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(String(10), default="MAJOR")  # CRITICAL | MAJOR | MINOR | TRIVIAL
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    status: Mapped[str] = mapped_column(String(20), default="NEW", index=True)  # §4-5
    assignee_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignee_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    found_in_result_id: Mapped[str | None] = mapped_column(ForeignKey("test_results.id", ondelete="SET NULL"), nullable=True, index=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ReportTemplate(Base):
    """SI-J: a report template — which sections (from the kind's sections, plus the user's own) and an optional DOCX
    form (header, footer, styles). project_id NULL = common template. The built-in sections of each kind stay in
    services/report/kinds.py and are used when a report has no template."""

    __tablename__ = "report_templates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(200))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSON)  # [{key, title, guide?}]
    docx_path: Mapped[str | None] = mapped_column(String(500), nullable=True)  # relative to storage_dir
    docx_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    docx_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    docx_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(50), default="system")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
