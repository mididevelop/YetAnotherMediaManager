"""Checks of the status page without a database or server."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from yamm.apps.thumbnail_viewer import status_api
from yamm.apps.thumbnail_viewer.status_api import (
    CatalogSize,
    Check,
    Level,
    Storage,
    agent_check,
    backup_check,
    disk_check,
    jobs_check,
    maintenance_check,
    size_check,
    watch_check,
    worst,
)
from yamm.apps.upscaler.remote import AgentClient
from yamm.backup import BackupFile, BackupInfo, BackupOptions
from yamm.shared.catalogs import Catalog
from yamm.shared.db_maintenance import TableStatus
from yamm.shared.jobs import Job, JobStatus

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def _backup(age: timedelta, verified: str | None = "list") -> BackupFile:
    info = BackupInfo("0.26.2", "rev", "yamm", verified=verified)
    return BackupFile(Path("yamm-x.dump"), 1, NOW - age, info)


def _job(kind: str, status: JobStatus, finished: timedelta | None = None) -> Job:
    done = NOW - finished if finished is not None else None
    return Job(kind, {}, status=status, finished_at=done, error="kaputt")


def test_worst_ignores_off_and_defaults_to_ok() -> None:
    def check(level: Level) -> Check:
        return Check("k", "l", level, "")

    assert worst([]) is Level.OK
    assert worst([check(Level.OFF)]) is Level.OK
    assert worst([check(Level.OK), check(Level.WARN), check(Level.OFF)]) is Level.WARN
    assert worst([check(Level.WARN), check(Level.ERROR)]) is Level.ERROR


def test_backup_age_and_failures() -> None:
    options = BackupOptions(interval_hours=24)
    fresh = backup_check(options, [_backup(timedelta(hours=5))], None, NOW)
    assert fresh.level is Level.OK and "gelesen" in fresh.detail
    tested = backup_check(options, [_backup(timedelta(hours=5), "restore")], None, NOW)
    assert "testweise wiederhergestellt" in tested.detail
    old = backup_check(options, [_backup(timedelta(days=3))], None, NOW)
    assert old.level is Level.WARN and "überfällig" in old.detail
    assert backup_check(options, [], None, NOW).level is Level.WARN
    failed = backup_check(
        options, [_backup(timedelta(hours=1))], _job("backup", JobStatus.FAILED), NOW
    )
    assert failed.level is Level.ERROR and "kaputt" in failed.detail
    # no schedule: nothing to warn about, even without a backup
    manual = BackupOptions(interval_hours=0)
    assert backup_check(manual, [], None, NOW).level is Level.OFF
    assert backup_check(manual, [_backup(timedelta(days=30))], None, NOW).level is Level.OFF


def test_jobs_report_only_recent_failures() -> None:
    jobs = [
        _job("folder_import", JobStatus.RUNNING),
        _job("backup", JobStatus.FAILED, finished=timedelta(hours=2)),
        _job("check", JobStatus.FAILED, finished=timedelta(days=3)),
    ]
    check = jobs_check(jobs, NOW)
    assert check.level is Level.WARN
    assert (
        "1 aktiv (folder_import)" in check.detail
        and "1 in 24 h fehlgeschlagen (backup)" in check.detail
    )
    assert jobs_check([jobs[2]], NOW).level is Level.OK


def test_watched_folders_with_errors() -> None:
    def folder(path: str, error: str | None) -> SimpleNamespace:
        return SimpleNamespace(path=path, error=error)

    assert watch_check([], 10).level is Level.OFF
    assert watch_check([folder("/a", None)], 10).level is Level.OK  # type: ignore[list-item]
    broken = watch_check([folder("/a", None), folder("/b", "nicht erreichbar")], 10)  # type: ignore[list-item]
    assert broken.level is Level.WARN and "/b" in broken.detail


def test_agent_not_configured_or_unreachable() -> None:
    assert agent_check(None).level is Level.OFF
    down = agent_check(AgentClient("http://127.0.0.1:9"))  # nothing listens on the discard port
    assert down.level is Level.ERROR and "not reachable" in down.detail


def test_disk_levels(tmp_path: Path, monkeypatch) -> None:  # noqa: ANN001
    def usage(free: int, total: int = 100 * status_api.GIB):  # noqa: ANN202
        return lambda _path: SimpleNamespace(free=free, total=total, used=total - free)

    monkeypatch.setattr(status_api.shutil, "disk_usage", usage(50 * status_api.GIB))
    assert disk_check("d", "Platz", tmp_path).level is Level.OK
    monkeypatch.setattr(status_api.shutil, "disk_usage", usage(3 * status_api.GIB))
    assert disk_check("d", "Platz", tmp_path).level is Level.WARN
    # a large disk is low at 5 % even with more than 5 GiB free
    big = 1000 * status_api.GIB
    monkeypatch.setattr(status_api.shutil, "disk_usage", usage(40 * status_api.GIB, big))
    assert disk_check("d", "Platz", tmp_path).level is Level.WARN
    monkeypatch.setattr(status_api.shutil, "disk_usage", usage(status_api.GIB // 2))
    assert disk_check("d", "Platz", tmp_path).level is Level.ERROR
    # a folder that does not exist yet is measured at its nearest parent
    monkeypatch.setattr(status_api.shutil, "disk_usage", usage(50 * status_api.GIB))
    later = disk_check("d", "Platz", tmp_path / "neu" / "tiefer")
    assert later.level is Level.OK and "angelegt" in later.detail


def test_maintenance_check() -> None:
    def check(catalog: Catalog, last: Job | None = None, *, scheduled: bool = True) -> Check:
        return maintenance_check(catalog, last, NOW, scheduled=scheduled)

    never = Catalog("yamm", "Standard", maintenance_hour=3)
    assert check(never).level is Level.OK
    assert check(never).detail.startswith("Noch nie gewartet, nächste ab 01.11. 03:00")
    assert check(never, scheduled=False).level is Level.OFF
    assert check(Catalog("yamm", "Standard", maintenance_days=0)).level is Level.OFF

    recent = Catalog(
        "yamm",
        "Standard",
        maintenance_at=NOW - timedelta(days=2),
        maintenance_result={"pruned_embeddings": 12, "pruned_removed_files": 3},
    )
    assert check(recent).level is Level.OK
    assert (
        "vor 2.0 Tagen, 12 verwaiste Embeddings gelöscht,"
        " 3 Einträge verschwundener Dateien vergessen" in check(recent).detail
    )
    overdue = Catalog("yamm", "Standard", maintenance_at=NOW - timedelta(days=9))
    assert check(overdue).level is Level.WARN
    assert check(recent, _job("db_maintenance", JobStatus.FAILED)).level is Level.WARN
    assert check(recent, _job("db_maintenance", JobStatus.RUNNING)).detail == "Wartung läuft"


def test_size_check() -> None:
    mib = 1024**2
    tables = [TableStatus("image_embeddings", 300 * mib, 120 * mib, 9000, 0, None, None)]
    one = Storage([CatalogSize("yamm", "Standard", 512 * mib, active=True)], tables)
    check = size_check(one)
    assert check.level is Level.OK
    assert check.detail == "Dieser Katalog 512,0 MB, größte Tabelle image_embeddings (300,0 MB)"

    other = CatalogSize("yamm_privat", "Privat", 1536 * mib, active=False)
    two = Storage([*one.catalogs, other], [])
    assert size_check(two).detail == "Dieser Katalog 512,0 MB, alle 2 Kataloge 2,0 GB"

    broken = size_check(None, "OperationalError: weg")
    assert broken.level is Level.WARN and "weg" in broken.detail
