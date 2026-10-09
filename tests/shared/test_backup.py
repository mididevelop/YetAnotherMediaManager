"""Backup commands, options, pruning and schedule (no database needed)."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from yamm.apps.thumbnail_viewer.backup_api import backup_due
from yamm.backup import (
    BackupFile,
    BackupInfo,
    BackupOptions,
    BackupSettings,
    PgTools,
    archive_database,
    info_path,
    list_backups,
    prune,
    read_info,
    restorable,
    write_info,
)
from yamm.initdb import _migrations
from yamm.shared.database import DatabaseSettings
from yamm.shared.jobs import Job, JobStatus

DB = DatabaseSettings(url="postgresql+asyncpg://yamm:secret@db.local:5433/yamm")


def test_commands_in_a_container_and_locally() -> None:
    cmd, _ = PgTools(container="yamm-postgres", docker="docker.exe").command("pg_dump", DB, "-Fc")
    assert cmd == [
        "docker.exe", "exec", "-i", "-e", "PGPASSWORD=secret", "yamm-postgres",
        "pg_dump", "-U", "yamm", "-d", "yamm", "-Fc",
    ]  # fmt: skip
    cmd, env = PgTools().command("pg_restore", DB, "--clean", database="other_test")
    assert cmd == [
        "pg_restore", "-h", "db.local", "-p", "5433", "-U", "yamm", "-d", "other_test", "--clean",
    ]  # fmt: skip
    assert env["PGPASSWORD"] == "secret"
    cmd, _ = PgTools(container="c").command("pg_restore", DB, "--list", connect=False)
    assert cmd == ["docker", "exec", "-i", "c", "pg_restore", "--list"]


def test_options_from_config_and_ui(tmp_path: Path) -> None:
    assert BackupSettings().defaults.interval_hours == 0  # inert unless configured
    config = {
        "_base_dir": str(tmp_path),
        "Backup": {"Dir": "bak", "Keep": "3", "IntervalHours": "12", "StateFile": "state.json"},
    }
    settings = BackupSettings.from_config(config)
    assert settings.options() == BackupOptions(tmp_path / "bak", 3, 12, True)
    assert settings.container == "yamm-postgres" and settings.docker is None

    chosen = BackupOptions(tmp_path / "elsewhere", 5, 0, False)
    settings.save_options(chosen)
    assert BackupSettings.from_config(config).options() == chosen
    (tmp_path / "state.json").write_text("{broken")
    assert settings.options() == settings.defaults


def test_list_and_prune_keep_the_newest(tmp_path: Path) -> None:
    for day in range(1, 5):
        path = tmp_path / f"yamm-2026-10-0{day}_120000.dump"
        path.write_bytes(b"x" * day)
        stamp = datetime(2026, 10, day, 12).timestamp()
        os.utime(path, (stamp, stamp))
    (tmp_path / "other.dump").write_text("not ours")
    (tmp_path / "yamm_privat-2026-10-05_120000.dump").write_text("another catalog")
    names = [b.path.name for b in list_backups(tmp_path)]
    assert names[0] == "yamm-2026-10-04_120000.dump" and len(names) == 4

    gone = prune(tmp_path, 2)
    assert sorted(p.name for p in gone) == [
        "yamm-2026-10-01_120000.dump",
        "yamm-2026-10-02_120000.dump",
    ]
    assert len(list_backups(tmp_path)) == 2 and (tmp_path / "other.dump").exists()
    assert [b.path.name for b in list_backups(tmp_path, "yamm_privat")] == [
        "yamm_privat-2026-10-05_120000.dump"
    ]
    assert archive_database(tmp_path / "yamm_privat-2026-10-05_120000.dump") == "yamm_privat"
    assert archive_database(tmp_path / "other.dump") is None
    assert list_backups(tmp_path / "missing") == []


def test_schedule() -> None:
    now = datetime(2026, 10, 6, 12, tzinfo=UTC)
    daily = BackupOptions(Path("/b"), 10, 24, True)
    old = [BackupFile(Path("/b/a"), 1, now - timedelta(hours=25))]
    fresh = [BackupFile(Path("/b/a"), 1, now - timedelta(hours=2))]
    assert backup_due(daily, [], None, now)
    assert backup_due(daily, old, None, now)
    assert not backup_due(daily, fresh, None, now)
    assert not backup_due(BackupOptions(Path("/b"), 10, 0, True), [], None, now)

    failed = Job(kind="backup", params={})
    failed.status, failed.created_at = JobStatus.FAILED, now - timedelta(minutes=20)
    assert not backup_due(daily, old, failed, now)  # retried an hour later at the earliest
    failed.created_at = now - timedelta(hours=2)
    assert backup_due(daily, old, failed, now)
    running = Job(kind="backup", params={})
    running.status, running.created_at = JobStatus.RUNNING, now - timedelta(hours=3)
    assert not backup_due(daily, old, running, now)


def test_info_is_written_read_and_pruned_with_the_archive(tmp_path: Path) -> None:
    old = tmp_path / "yamm-2026-10-01_120000.dump"
    new = tmp_path / "yamm-2026-10-02_120000.dump"
    for day, path in ((1, old), (2, new)):
        path.write_bytes(b"x")
        stamp = datetime(2026, 10, day, 12).timestamp()
        os.utime(path, (stamp, stamp))
    info = BackupInfo("0.3.0", "d5f1b3c7a902", "yamm", embeddings=False)
    write_info(new, info)
    write_info(old, info)
    assert info_path(new).name == "yamm-2026-10-02_120000.dump.json"
    assert read_info(new) == info
    assert [b.info for b in list_backups(tmp_path)] == [info, info]  # JSON files not listed

    info_path(old).write_text("{broken")
    assert read_info(old) is None
    assert prune(tmp_path, 1) == [old]
    assert sorted(p.name for p in tmp_path.iterdir()) == [new.name, info_path(new).name]


def test_restorable_compares_the_schema_with_the_migrations() -> None:
    head = _migrations().get_heads()[0]
    assert restorable(None)[0] is True  # backups made before versions were stored
    ok, note = restorable(BackupInfo("0.2.0", head, "yamm"))
    assert ok and "the schema of this YAMM" in note
    ok, note = restorable(BackupInfo("0.1.0", "c4e8a2f61d35", "yamm"))
    assert ok and "older schema, migrated" in note
    ok, note = restorable(BackupInfo("9.0.0", "0123456789ab", "yamm"))
    assert not ok and "made by YAMM 9.0.0" in note and "update it first" in note
    assert restorable(BackupInfo("0.3.0", None, "yamm"))[0] is True  # revision unreadable
