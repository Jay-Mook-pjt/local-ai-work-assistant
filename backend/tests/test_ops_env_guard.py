"""Ops/dev separation PHASE 1: the development profile refuses production data; cookie name; running version."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import version as app_version
from app.config import Settings
from app.ops import env_guard

PROD = Path("/srv/prod-checkout")


def _dev(root: Path, **over) -> Settings:
    base = {
        "app_env": "dev",
        "prod_root": str(PROD),
        "session_cookie_name": "lawa_dev_session",
        "backend_port": 8001,
        "database_url": "postgresql+psycopg://lawa_dev:x@127.0.0.1:5433/lawa_dev",
        "storage_dir": root / "storage",
        "log_dir": root / "logs",
        "backup_dir": root / "database" / "backups",
        "smtp_host": "",
        "smtp_from": "",
        "smtp_keychain_service": "",
    }
    base.update(over)
    return Settings(_env_file=None, **base)


def test_a_proper_development_profile_passes(tmp_path):
    assert env_guard.problems(_dev(tmp_path), tmp_path) == []


@pytest.mark.parametrize(
    ("over", "needle"),
    [
        ({"database_url": "postgresql+psycopg://lawa:x@127.0.0.1:5432/lawa"}, "운영 DB 포트"),
        ({"database_url": "postgresql+psycopg://lawa_dev:x@127.0.0.1:5433/lawa"}, "운영 DB 이름"),
        ({"database_url": "postgresql+psycopg://lawa_dev:x@127.0.0.1/lawa_dev"}, "운영 DB 포트(5432)"),  # no port = 5432
        ({"database_url": f"sqlite:///{PROD}/database/meeting.db"}, "SQLite DB가 개발 폴더 밖"),
        ({"storage_dir": PROD / "storage"}, "STORAGE_DIR"),
        ({"log_dir": PROD / "logs"}, "LOG_DIR"),
        ({"backup_dir": PROD / "database" / "backups"}, "BACKUP_DIR"),
        ({"backend_port": 8000}, "운영 백엔드 포트"),
        ({"session_cookie_name": "lawa_session"}, "운영 로그인 쿠키"),
        ({"smtp_host": "smtp.example.com"}, "SMTP"),
        ({"smtp_keychain_service": "mail"}, "SMTP"),
        ({"prod_root": ""}, "PROD_ROOT"),
    ],
)
def test_each_way_to_reach_production_is_refused(tmp_path, over, needle):
    found = env_guard.problems(_dev(tmp_path, **over), tmp_path)
    assert any(needle in p for p in found), found
    with pytest.raises(env_guard.ProductionDataError):
        env_guard.check(_dev(tmp_path, **over), tmp_path)


def test_running_the_dev_profile_from_the_production_folder_is_refused(tmp_path):
    found = env_guard.problems(_dev(tmp_path, prod_root=str(tmp_path)), tmp_path)
    assert any("운영 폴더" in p for p in found)


def test_messages_never_contain_the_database_password(tmp_path):
    s = _dev(tmp_path, database_url="postgresql+psycopg://lawa:s3cret-pw@127.0.0.1:5432/lawa")
    assert "s3cret-pw" not in "\n".join(env_guard.problems(s, tmp_path))


def test_other_profiles_are_not_checked(tmp_path):
    s = _dev(tmp_path, app_env="development", database_url="postgresql+psycopg://lawa:x@127.0.0.1:5432/lawa", backend_port=8000,
             session_cookie_name="lawa_session", prod_root="")
    assert env_guard.problems(s, tmp_path) == []


def test_get_settings_runs_the_guard_before_anything_else(monkeypatch, tmp_path):
    from app import config

    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("PROD_ROOT", str(config.PROJECT_ROOT))  # = "this is the production folder"
    config.get_settings.cache_clear()
    try:
        with pytest.raises(env_guard.ProductionDataError):
            config.get_settings()
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()
    assert config.get_settings().app_env == "test"


def test_the_login_cookie_name_comes_from_the_settings(anon, db, monkeypatch):
    from app import config
    from app.core import auth

    auth.create_user(db, "devuser", "correct-horse-1")
    monkeypatch.setenv("SESSION_COOKIE_NAME", "lawa_dev_session")
    config.get_settings.cache_clear()
    try:
        r = anon.post("/api/auth/login", json={"username": "devuser", "password": "correct-horse-1"})
        assert r.status_code == 200 and "lawa_dev_session=" in r.headers["set-cookie"] and "lawa_session=" not in r.headers["set-cookie"]
        assert anon.get("/api/meetings").status_code == 200  # the server reads the same name back
        anon.cookies.clear()
        anon.cookies.set("lawa_session", "whatever")  # the production cookie of the same browser means nothing here
        assert anon.get("/api/meetings").status_code == 401
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()


def test_health_reports_version_and_commit(anon, monkeypatch):
    monkeypatch.setattr(app_version, "_CACHE", None)
    h = anon.get("/api/health").json()
    assert h["version"] == (Path(app_version.PROJECT_ROOT / "VERSION").read_text().strip())
    assert h["commit"] is None or len(h["commit"]) == 7
    assert h["env"] == "test"


def test_a_release_without_git_reads_release_commit(monkeypatch, tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n")
    (tmp_path / "RELEASE_COMMIT").write_text("abcdef1\n")
    monkeypatch.setattr(app_version, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(app_version, "_CACHE", None)
    v = app_version.current()
    assert (v.version, v.commit, v.dirty) == ("1.2.3", "abcdef1", None)


def test_an_installed_release_inside_a_git_folder_still_reports_the_release(monkeypatch, tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n")
    (tmp_path / "RELEASE_COMMIT").write_text("abcdef1\n")
    monkeypatch.setattr(app_version, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(app_version, "_CACHE", None)
    monkeypatch.setattr(app_version, "_git", lambda *a: "9999999")  # the folder around it is some other git checkout
    v = app_version.current()
    assert (v.version, v.commit, v.dirty) == ("1.2.3", "abcdef1", None)
