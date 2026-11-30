"""SI-L operations: the daily backup (keeps 30 daily backups, never touches other backups) and the log archive."""

from __future__ import annotations

import gzip
import shutil

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.ops import backup, logs
from app.services import admin


@pytest.fixture(autouse=True)
def empty_backup_folder():
    d = admin.backup_dir()
    assert "lawa-test-" in str(d)  # the test folder, never the real database/backups
    shutil.rmtree(d, ignore_errors=True)
    yield
    shutil.rmtree(d, ignore_errors=True)


def _fake(name: str) -> None:
    d = admin.backup_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(b"x")


def test_daily_backup_keeps_only_the_newest_daily_ones(db):
    ext = ".db" if db.get_bind().dialect.name == "sqlite" else ".dump"
    for day in range(1, 6):
        _fake(f"meeting-daily-202611{day:02d}-030000{ext}")
    _fake(f"meeting-manual-20261101-120000{ext}")
    _fake("meeting-before-v0005-20261101-000000.db")
    _fake("notes.txt")
    r = backup.run("daily", keep=3)
    names = sorted(p.name for p in admin.backup_dir().iterdir())
    assert r["backup"] in names and r["size"] > 0
    assert sorted(r["pruned"]) == [f"meeting-daily-2026110{d}-030000{ext}" for d in (1, 2, 3)]  # the oldest three of 5+1
    assert f"meeting-manual-20261101-120000{ext}" in names and "meeting-before-v0005-20261101-000000.db" in names and "notes.txt" in names
    assert len([n for n in names if "-daily-" in n]) == 3
    a = db.scalar(select(AuditLog).where(AuditLog.action == "BACKUP_CREATE"))
    assert a.actor == "system" and a.detail["pruned"] == r["pruned"]


def test_keep_zero_keeps_everything_and_bad_labels_are_refused(db):
    for day in range(1, 4):
        _fake(f"meeting-daily-202611{day:02d}-030000.db")
    assert backup.run("daily", keep=0)["pruned"] == []
    for bad in ("manual", "x", "Daily", "a/b"):
        with pytest.raises(ValueError):
            backup.run(bad, keep=1)


def test_nothing_is_pruned_when_the_backup_fails(db, monkeypatch):
    for day in range(1, 5):
        _fake(f"meeting-daily-202611{day:02d}-030000.db")

    def boom(label):
        raise admin.AdminError("디스크 가득 참", 500)

    monkeypatch.setattr(admin, "create_backup", boom)
    assert backup.main(["--keep", "1"]) == 1
    assert len(list(admin.backup_dir().iterdir())) == 4


def test_big_logs_are_archived_not_deleted(tmp_path):
    big = tmp_path / "backend.out.log"
    big.write_bytes(b"line\n" * 100)
    small = tmp_path / "worker.out.log"
    small.write_bytes(b"ok\n")
    out = logs.archive(tmp_path, limit=100)
    assert len(out) == 1 and big.stat().st_size == 0 and small.read_bytes() == b"ok\n"
    with gzip.open(tmp_path / "archive" / out[0]) as f:
        assert f.read() == b"line\n" * 100
    assert logs.archive(tmp_path, limit=100) == []  # an emptied log is left alone
