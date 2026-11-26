"""Built-in workflows. Each step reuses an existing service; nothing here sends, deletes or changes a
record's status except `review_report`'s approve handler (finalising the report the person approved)."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from app.models import Job, Meeting, MeetingMinutes, OutboundEmail, Project, Report
from app.schemas.meeting import ACTIVE_JOB_STATUSES
from app.services import job_service, settings_service
from app.services.report import ReportError, service as rservice
from app.workflows import WorkflowError
from app.workflows.engine import Ctx, Definition, Result, Step, register

# ---- shared steps ---------------------------------------------------------------------------------


def _latest_job(db, meeting_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.meeting_id == meeting_id).order_by(Job.created_at.desc()).limit(1))


def analyze(ctx: Ctx) -> Result:
    """Meeting analysis = the existing pipeline (STT → diarization → project history → minutes → tasks),
    whose own steps are recorded per job. Starts it when audio is there and nothing ran yet."""
    db, mid = ctx.db, ctx.params["meeting_id"]
    m = db.get(Meeting, mid)
    if m is None:
        return Result.failed("회의가 삭제되었습니다.")
    job = _latest_job(db, mid)
    minutes = db.scalar(select(MeetingMinutes.id).where(MeetingMinutes.meeting_id == mid))
    if job is not None and job.status in ACTIVE_JOB_STATUSES:
        return Result.waiting(f"회의 분석 중 — {job.message or job.status} ({job.progress}%)")
    if minutes and (job is None or job.status == "COMPLETED"):
        return Result.done("회의록이 준비되었습니다.", meeting_job_id=job.id if job else None)
    started = (ctx.step.output or {}).get("started_attempt")
    if job is not None and job.status == "FAILED" and started == ctx.step.attempt:
        return Result.failed(f"회의 분석 실패: {job.error or '원인 미상'}")
    if m.audio is None:
        return Result.failed("음성 파일이 없습니다. 회의 화면에서 음성을 올린 뒤 다시 실행하세요.")
    try:
        job_service.enqueue(db, m, llm_model=settings_service.llm_model(db)[0])
    except job_service.JobConflictError as exc:
        return Result.waiting(str(exc))
    ctx.step.output = {"started_attempt": ctx.step.attempt}
    db.commit()
    return Result.waiting("회의 분석을 시작했습니다(음성 인식 → 화자 분리 → 과거 회의 조회 → 회의록·업무 추출).")


def _report(ctx: Ctx) -> Report | None:
    rid = ctx.data.get("report_id")
    return ctx.db.get(Report, rid) if rid else None


def make_draft_report(kind: str):
    def run(ctx: Ctx) -> Result:
        if _report(ctx) is not None:
            return Result.done("보고서 초안 작업이 이미 있습니다.")
        p = ctx.params
        try:
            r = rservice.create(ctx.db, kind=kind, by=ctx.execution.created_by, meeting_id=p.get("meeting_id"), project_id=p.get("project_id"),
                                period_start=date.fromisoformat(p["period_start"]) if p.get("period_start") else None,
                                period_end=date.fromisoformat(p["period_end"]) if p.get("period_end") else None)
        except ReportError as exc:
            return Result.failed(str(exc))
        return Result.done(f"보고서 초안 작업을 만들었습니다: {r.title}", report_id=r.id)

    return run


def wait_report(ctx: Ctx) -> Result:
    r = _report(ctx)
    if r is None:
        return Result.failed("보고서가 삭제되었습니다.")
    if r.generation == "READY" and r.current_version:
        return Result.done(f"초안 v{r.current_version}이 준비되었습니다.")
    if r.generation == "PENDING":
        return Result.waiting("보고서 초안을 작성하는 중입니다(회의 분석이 있으면 그 다음 순서).")
    started = (ctx.step.output or {}).get("regenerated_attempt")
    if ctx.step.attempt > 1 and started != ctx.step.attempt:  # retry: ask for a new draft once per attempt
        try:
            rservice.regenerate(ctx.db, r, ctx.execution.created_by, confirm=True)
        except ReportError as exc:
            return Result.failed(str(exc))
        ctx.step.output = {"regenerated_attempt": ctx.step.attempt}
        ctx.db.commit()
        return Result.waiting("보고서 초안을 다시 만드는 중입니다.")
    return Result.failed(r.generation_message or "보고서 초안을 만들지 못했습니다.")


def finalize_report(ctx: Ctx, by: str) -> None:
    r = _report(ctx)
    if r is None:
        raise WorkflowError("보고서가 삭제되었습니다.", 409)
    if r.status == "FINAL":
        return
    try:
        rservice.finalize(ctx.db, r)
    except ReportError as exc:
        raise WorkflowError(str(exc), exc.status_code) from exc


def mail_sent(ctx: Ctx) -> Result:
    """Done when the person has sent the report through the mail screen (its own preview + approval)."""
    r = _report(ctx)
    if r is None:
        return Result.failed("보고서가 삭제되었습니다.")
    since = ctx.step.started_at
    sent = ctx.db.scalar(select(OutboundEmail).where(OutboundEmail.report_id == r.id, OutboundEmail.status == "SENT", OutboundEmail.sent_at >= since)
                         .order_by(OutboundEmail.sent_at.desc()).limit(1)) if since else None
    if sent is not None:
        return Result.done(f"{len(sent.to) + len(sent.cc)}명에게 발송됨: {sent.subject}", email_id=sent.id)
    return Result.waiting("메일 화면에서 미리보기를 확인하고 직접 보내면 이 단계가 끝납니다. 보내지 않으려면 건너뛰세요.")


REVIEW_MINUTES = Step(
    "review_minutes", "회의록 검토", "APPROVAL",
    guide="회의 화면에서 회의록·후속 업무·프로젝트 메모리 제안을 확인하고 필요하면 수정·승인한 뒤, 여기서 ‘승인’을 누르세요. "
          "이 승인은 다음 단계(보고서 초안)로 넘어가는 확인이며 회의록 내용은 바꾸지 않습니다.",
    link=lambda ex: f"/meetings/{ex.params.get('meeting_id')}",
)
WAIT_REPORT = Step("wait_report", "보고서 초안 작성", "WAIT", run=wait_report, link=lambda ex: f"/reports/{ex.context['report_id']}" if ex.context.get("report_id") else None)
REVIEW_REPORT = Step(
    "review_report", "보고서 검토·확정", "APPROVAL", on_approve=finalize_report,
    guide="보고서 화면에서 초안을 근거와 대조해 확인하고 필요하면 수정하세요. ‘승인’하면 보고서가 확정됩니다(반려하면 워크플로가 끝나고 보고서는 초안으로 남습니다).",
    link=lambda ex: f"/reports/{ex.context['report_id']}" if ex.context.get("report_id") else None,
)
SEND_MAIL = Step(
    "send_mail", "메일 발송", "USER", run=mail_sent, skippable=True,
    guide="메일 화면에서 받는 사람과 내용을 확인하고 미리보기 → 보내기로 직접 발송하세요. 워크플로는 메일을 보내지 않습니다.",
    link=lambda ex: f"/emails?report={ex.context['report_id']}" if ex.context.get("report_id") else None,
)


# ---- definitions -------------------------------------------------------------------------------------


def _start_meeting(db, params: dict) -> dict:
    mid = params.get("meeting_id")
    m = db.get(Meeting, mid) if mid else None
    if m is None:
        raise WorkflowError("회의를 선택하세요.", 422)
    return {"project_id": m.project_id, "target_id": m.id, "params": {"meeting_id": m.id}}


def _start_weekly(db, params: dict) -> dict:
    pid = params.get("project_id")
    p = db.get(Project, pid) if pid else None
    if p is None:
        raise WorkflowError("프로젝트를 선택하세요.", 422)
    try:
        start = date.fromisoformat(params["period_start"]) if params.get("period_start") else None
        end = date.fromisoformat(params["period_end"]) if params.get("period_end") else None
    except ValueError as exc:
        raise WorkflowError("기간 형식이 올바르지 않습니다.", 422) from exc
    if not start or not end:
        today = date.today()
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    if start > end:
        raise WorkflowError("시작일이 종료일보다 늦습니다.", 422)
    return {"project_id": p.id, "target_id": p.id, "dedupe_suffix": start.isoformat(),
            "params": {"project_id": p.id, "period_start": start.isoformat(), "period_end": end.isoformat()}}


register(Definition(
    "meeting_to_report", "회의 → 보고서 → 메일",
    "회의 분석이 끝나면 회의록을 검토하고, 회의 결과 보고서 초안을 만들어 검토·확정한 뒤 메일로 공유합니다.",
    "meeting",
    (
        Step("analyze", "회의 분석", "WAIT", run=analyze, link=lambda ex: f"/meetings/{ex.params.get('meeting_id')}"),
        REVIEW_MINUTES,
        Step("draft_report", "보고서 초안 요청", "AUTO", run=make_draft_report("MEETING")),
        WAIT_REPORT,
        REVIEW_REPORT,
        SEND_MAIL,
    ),
    start=_start_meeting,
))

register(Definition(
    "weekly_report", "주간 보고 → 메일",
    "프로젝트의 한 주 기록으로 주간업무보고 초안을 만들어 검토·확정한 뒤 메일로 공유합니다.",
    "project",
    (
        Step("draft_report", "보고서 초안 요청", "AUTO", run=make_draft_report("WEEKLY")),
        WAIT_REPORT,
        REVIEW_REPORT,
        SEND_MAIL,
    ),
    start=_start_weekly,
))
