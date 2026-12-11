"""``yamm-db``: status, prune (counting first, a recent backup), the report."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from yamm import db_cli
from yamm.backup import BackupFile, BackupOptions, BackupSettings
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import DatabaseStatus, MaintenanceOptions, Setting, TableStatus

NOW = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)
OPTIONS = MaintenanceOptions(prune_after_days=30)


async def _jobs(db: DatabaseSettings, *rows: tuple[str, str, int]) -> None:
    """Replace the stored jobs by ``(id, status, finished days ago)``."""
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM jobs"))
            for job_id, status, days in rows:
                await conn.execute(
                    text(
                        "INSERT INTO jobs (id, app, kind, status, params, created_at, finished_at)"
                        " VALUES (:id, 'thumbnail_viewer', 'backup', :status, '{}',"
                        " now() - make_interval(days => :days),"
                        " now() - make_interval(days => :days))"
                    ),
                    {"id": job_id, "status": status, "days": days},
                )
    finally:
        await engine.dispose()


async def test_prune_counts_first_then_deletes_old_finished_jobs(
    test_database: DatabaseSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    await _jobs(test_database, ("old", "done", 40), ("new", "failed", 2), ("run", "running", 40))
    try:
        counted = await db_cli.run(
            "prune", test_database, options=OPTIONS, jobs_days=30, dry_run=True
        )
        assert counted == {"embeddings": 0, "waiting": 0, "files": 0, "jobs": 1, "undo": 0}
        assert "would delete 0 embeddings" in capsys.readouterr().out
        done = await db_cli.run("prune", test_database, options=OPTIONS, jobs_days=30)
        assert done == {"embeddings": 0, "files": 0, "jobs": 1, "undo": 0}
        assert await db_cli.run("prune", test_database, options=OPTIONS, jobs_days=0) == {
            "embeddings": 0,
            "files": 0,
            "jobs": 0,
            "undo": 0,
        }
    finally:
        await _jobs(test_database)


async def test_status_prints_every_table(
    test_database: DatabaseSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    result = await db_cli.run("status", test_database, options=OPTIONS, jobs_days=30)
    out = capsys.readouterr().out
    assert result["size"] > 0
    assert "catalog_images" in out and "shared_buffers=" in out
    assert "within the 30 days grace period" in out


def test_render_status_warns_about_lost_statistics_instead_of_unused_indexes() -> None:
    status = DatabaseStatus(
        "yamm",
        5 * 1024**2,
        [TableStatus("catalog_images", 4 * 1024**2, 1024**2, 1200, 0, None, None)],
        [],
        3,
        4,
        [Setting("shared_buffers", "128MB", "below 256 MB: slow index builds / cache misses")],
        None,
        7,
        None,
        stats_lost=True,
    )
    out = db_cli.render_status(status, 30)
    assert out.startswith("yamm: 5.0 MB\n  maintenance: every 7 days, last never")
    assert "lost its statistics" in out
    assert "3 due for pruning, 4 within the 30 days grace period" in out
    assert "warning: shared_buffers below 256 MB" in out


def test_prune_takes_a_recent_backup_or_writes_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, test_database: DatabaseSettings
) -> None:
    backups = BackupSettings(defaults=BackupOptions(directory=tmp_path))
    archive = tmp_path / "yamm_test-2026-11-22_100000.dump"
    existing = [BackupFile(archive, 1, NOW - timedelta(hours=2))]
    written: list[Path] = []

    def create(_tools: object, _db: object, directory: Path) -> BackupFile:
        path = directory / "yamm_test-2026-11-22_120000.dump"
        written.append(path)
        return BackupFile(path, 1, NOW)

    monkeypatch.setattr(db_cli, "find_tools", lambda _settings: object())
    monkeypatch.setattr(db_cli, "create_backup", create)
    monkeypatch.setattr(db_cli, "list_backups", lambda _dir, _db: existing)
    assert db_cli.ensure_backup(test_database, backups, NOW) == archive
    assert written == []
    assert db_cli.ensure_backup(test_database, backups, NOW + timedelta(days=1)) == written[0]
