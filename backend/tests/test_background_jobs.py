"""PHASE C: generic background queue — dedupe, order, per-step retry, failure isolation."""

import pytest
from sqlalchemy import select

from app.models import BackgroundJob, BackgroundJobStep, JobStep
from app.services import background_jobs as bj
from tests.conftest import make_meeting, upload
from tests.test_jobs import engines  # noqa: F401 - fixture
from worker.main import run_once


@pytest.fixture
def kind():
    calls = {"a": 0, "b": 0, "fail_b": True}

    def handler(ctx):
        def a():
            calls["a"] += 1
            return {"pages": 3}

        def b():
            calls["b"] += 1
            if calls["fail_b"]:
                raise RuntimeError("index locked")
            return {"chunks": 7}

        out_a = ctx.step("extract", a)
        ctx.progress(50, "색인 중")
        out_b = ctx.step("index", b)
        return {**out_a, **out_b}

    bj.register("test_index", handler)
    yield calls
    bj.HANDLERS.pop("test_index", None)


def test_dedupe_and_unknown_kind(db, kind):
    bj.enqueue(db, "test_index", dedupe_key="doc:1")
    with pytest.raises(bj.DuplicateJobError):
        bj.enqueue(db, "test_index", dedupe_key="doc:1")
    bj.enqueue(db, "test_index", dedupe_key="doc:2")  # another target is fine
    with pytest.raises(ValueError):
        bj.enqueue(db, "nope")


def test_failed_step_is_retried_alone(db, kind):
    job = bj.enqueue(db, "test_index", dedupe_key="doc:1")
    assert run_once("w")
    db.expire_all()
    job = db.get(BackgroundJob, job.id)
    assert job.status == "FAILED" and "index locked" in job.error and (kind["a"], kind["b"]) == (1, 1)
    steps = {s.name: s.status for s in db.scalars(select(BackgroundJobStep).where(BackgroundJobStep.job_id == job.id))}
    assert steps == {"extract": "DONE", "index": "FAILED"}

    kind["fail_b"] = False
    bj.retry(db, job.id)
    with pytest.raises(bj.DuplicateJobError):
        bj.enqueue(db, "test_index", dedupe_key="doc:1")  # retry is pending: no duplicate
    assert run_once("w")
    db.expire_all()
    job = db.get(BackgroundJob, job.id)
    assert job.status == "COMPLETED" and job.result == {"pages": 3, "chunks": 7} and job.attempts == 2
    assert (kind["a"], kind["b"]) == (1, 2)  # the finished stage was not run again


def test_meeting_jobs_run_first(client, db, kind, media_dir, engines):  # noqa: F811
    kind["fail_b"] = False
    bg = bj.enqueue(db, "test_index")
    m = make_meeting(client)
    upload(client, m["id"], media_dir / "tone.wav", mime="audio/wav")
    client.post(f"/api/meetings/{m['id']}/analyze")
    assert run_once("w")
    db.expire_all()
    assert db.get(BackgroundJob, bg.id).status == "PENDING"  # the meeting went first
    assert run_once("w")
    db.expire_all()
    assert db.get(BackgroundJob, bg.id).status == "COMPLETED"
    # the meeting job recorded its stages
    names = [s.name for s in db.scalars(select(JobStep).order_by(JobStep.started_at))]
    assert names == ["PREPROCESSING", "TRANSCRIBING", "ANALYZING"] and all(s.status == "DONE" for s in db.scalars(select(JobStep)))


def test_missing_handler_and_interrupted_jobs(db, kind):
    job = bj.enqueue(db, "test_index")
    bj.HANDLERS.pop("test_index")
    assert run_once("w")
    db.expire_all()
    assert db.get(BackgroundJob, job.id).status == "FAILED"
    j2 = BackgroundJob(kind="x", status="RUNNING")
    db.add(j2)
    db.commit()
    assert bj.fail_interrupted(db) == 1
    db.expire_all()
    assert db.get(BackgroundJob, j2.id).status == "FAILED"
