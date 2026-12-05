"""Test setup: an isolated SQLite DB + storage dir, set BEFORE the app is imported."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="lawa-test-"))
# SI-L: TEST_DATABASE_URL=postgresql+psycopg://… runs the same tests on an (empty, throw-away) PostgreSQL database.
_TEST_DB = os.environ.get("TEST_DATABASE_URL")
# Every test drops and re-creates all tables: never against the production database (ops/dev PHASE 1).
if _TEST_DB and _TEST_DB.rstrip("/").rsplit("/", 1)[-1].split("?")[0] == "lawa":
    raise SystemExit("TEST_DATABASE_URL이 운영 DB(lawa)입니다. 테스트는 모든 테이블을 지웁니다 — 버리는 DB를 지정하세요.")
os.environ["DATABASE_URL"] = _TEST_DB or f"sqlite:///{_TMP / 'test.db'}"
os.environ["APP_ENV"] = "test"  # a shell with APP_ENV_FILE=.env.dev must not turn the test run into the dev profile
os.environ["SESSION_COOKIE_NAME"] = "lawa_session"
os.environ["BACKUP_DIR"] = str(_TMP / "backups")
os.environ["STORAGE_DIR"] = str(_TMP / "storage")
os.environ["LOG_DIR"] = str(_TMP / "logs")
os.environ["DIARIZATION_ENABLED"] = "false"  # tests inject a fake diarizer where needed
# Never touch the real Ollama from tests (no unload/ps calls against the running service).
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:9"
os.environ["LLM_UNLOAD_AFTER_JOB"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.session import Base, SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.media import find_binary  # noqa: E402


# SI-L: tests of SQLite-only behaviour (FTS5 virtual table, PRAGMA, SQLite DDL on the app engine) skip on PostgreSQL;
# tests/test_si_l_postgres.py covers the PostgreSQL side.
sqlite_only = pytest.mark.skipif(engine.dialect.name != "sqlite", reason="SQLite에서만 의미가 있는 검사")
postgres_only = pytest.mark.skipif(engine.dialect.name != "postgresql", reason="PostgreSQL로 실행할 때만 (TEST_DATABASE_URL)")


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean_state():
    """Fresh tables and empty storage for every test."""
    import app.models  # noqa: F401

    Base.metadata.drop_all(engine)
    init_db()
    with engine.begin() as conn:  # FTS5 virtual table is created by a migration, not by the ORM metadata
        conn.exec_driver_sql("DELETE FROM chunks_fts")
    storage = get_settings().storage_dir
    shutil.rmtree(storage, ignore_errors=True)
    storage.mkdir(parents=True)
    yield


TEST_USER, TEST_PASSWORD = "tester", "test-password-1"


def login(c: TestClient, username: str = TEST_USER, password: str = TEST_PASSWORD) -> None:
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text


@pytest.fixture
def client():
    """Authenticated client (PHASE C): a test user, logged in, sending the CSRF header."""
    from app.core import auth  # noqa: PLC0415

    auth.reset_throttle()
    with SessionLocal() as db:
        auth.create_user(db, TEST_USER, TEST_PASSWORD)
    with TestClient(app, headers={"X-Requested-With": "lawa"}) as c:
        login(c)
        yield c


@pytest.fixture
def anon():
    """Not logged in (but sends the CSRF header unless a test removes it)."""
    from app.core import auth  # noqa: PLC0415

    auth.reset_throttle()
    with TestClient(app, headers={"X-Requested-With": "lawa"}) as c:
        yield c


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


@pytest.fixture(scope="session")
def media_dir() -> Path:
    """Real audio/video files generated with ffmpeg (3 s, 440 Hz tone)."""
    d = _TMP / "media"
    d.mkdir(exist_ok=True)
    ff = find_binary("ffmpeg")
    tone = ["-f", "lavfi", "-i", "sine=frequency=440:duration=3"]
    jobs = {
        "tone.wav": [*tone, "-ac", "2", "-ar", "44100"],
        "tone.mp3": [*tone, "-c:a", "libmp3lame", "-b:a", "64k"],
        "tone.m4a": [*tone, "-c:a", "aac", "-b:a", "64k"],
        "clip.mp4": ["-f", "lavfi", "-i", "testsrc=duration=3:size=160x120:rate=10", *tone, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"],
        "silent_video.mp4": ["-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10", "-c:v", "libx264", "-pix_fmt", "yuv420p"],
    }
    for name, args in jobs.items():
        subprocess.run([ff, "-nostdin", "-loglevel", "error", "-y", *args, str(d / name)], check=True)
    return d


def make_meeting(client: TestClient, **overrides) -> dict:
    body = {
        "title": "테스트 회의",
        "meeting_date": "2026-11-20",
        "attendees": ["김민수", "이지은"],
        "purpose": "검증",
        "agenda": ["상품설명서 검증", "오류 조치"],
        "instructions": "",
    } | overrides
    r = client.post("/api/meetings", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def upload(client: TestClient, meeting_id: str, path: Path, filename: str | None = None, mime: str = "application/octet-stream"):
    with path.open("rb") as f:
        return client.post(f"/api/meetings/{meeting_id}/audio", files={"file": (filename or path.name, f, mime)})
