"""Real backups of the test database: pg_dump, pg_restore and the server's backup API.

The client tools run in the PostgreSQL container (``docker exec yamm-postgres``, in CI the
service container has that name) or locally; skipped when neither is reachable. Restores
go into a separate throw-away database, never into ``yamm_test`` or ``yamm``.
"""

import asyncio
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import insert, make_url, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.db import with_database
from yamm import __version__
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogCollection
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.backup import (
    BackupError,
    BackupSettings,
    PgTools,
    create_backup,
    find_tools,
    list_archive,
    read_info,
    record_verification,
    restore_backup,
    verify_listing,
    verify_restore,
)
from yamm.shared.database import DatabaseSettings, create_engine

RESTORE_DB = "yamm_restore_test"


@pytest.fixture(scope="module")
def tools() -> PgTools:
    try:
        return find_tools(BackupSettings())
    except BackupError as exc:
        pytest.skip(f"no pg_dump: {exc}")


async def _admin(db: DatabaseSettings, sql: str) -> None:
    url = make_url(db.url).set(database="postgres")
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as conn:
            await conn.execute(text(sql))
    finally:
        await engine.dispose()


async def _revision(db: DatabaseSettings) -> str | None:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(text("SELECT version_num FROM alembic_version"))
    finally:
        await engine.dispose()


async def test_dump_and_restore_into_another_database(
    tools: PgTools, test_database: DatabaseSettings, tmp_path: Path
) -> None:
    engine = create_engine(test_database)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM catalog_collections"))
            await conn.execute(insert(CatalogCollection).values(name="Urlaub", filter={"q": 1}))
        backup = await asyncio.to_thread(create_backup, tools, test_database, tmp_path)
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM catalog_collections"))
    finally:
        await engine.dispose()
    assert backup.path.name.startswith("yamm_test-") and backup.size > 0
    # the JSON file next to it names this YAMM and the schema revision of the database
    assert backup.info is not None
    assert (backup.info.yamm_version, backup.info.database) == (__version__, "yamm_test")
    assert backup.info.revision == await _revision(test_database)
    # a new archive was read back right after the dump
    assert backup.info.verified == "list" and backup.info.verified_at
    assert not list(tmp_path.glob("*.part"))
    contents = await asyncio.to_thread(list_archive, tools, test_database, backup.path)
    assert "TABLE DATA public catalog_collections" in contents

    await _admin(test_database, f'DROP DATABASE IF EXISTS "{RESTORE_DB}" WITH (FORCE)')
    await _admin(test_database, f'CREATE DATABASE "{RESTORE_DB}"')
    restored = DatabaseSettings(url=with_database(test_database.url, RESTORE_DB))
    try:
        await asyncio.to_thread(
            restore_backup, tools, test_database, backup.path, database=RESTORE_DB
        )
        engine = create_engine(restored)
        try:
            async with engine.connect() as conn:
                names = (await conn.execute(select(CatalogCollection.name))).scalars().all()
                version = await conn.scalar(text("SELECT version_num FROM alembic_version"))
        finally:
            await engine.dispose()
        assert names == ["Urlaub"] and version  # data and schema revision came back

        # restoring again over existing tables works too (--clean --if-exists)
        await asyncio.to_thread(
            restore_backup, tools, test_database, backup.path, database=RESTORE_DB
        )
    finally:
        await _admin(test_database, f'DROP DATABASE IF EXISTS "{RESTORE_DB}" WITH (FORCE)')


async def test_verify_restore_uses_a_scratch_database(
    tools: PgTools, test_database: DatabaseSettings, tmp_path: Path
) -> None:
    backup = await asyncio.to_thread(create_backup, tools, test_database, tmp_path)
    result = await asyncio.to_thread(verify_restore, tools, test_database, backup.path, backup.info)
    assert result.revision == await _revision(test_database) and result.images >= 0
    done = record_verification(backup.path, backup.info)
    assert done is not None and done.verified == "restore"
    info = read_info(backup.path)
    assert info is not None and info.verified == "restore" and info.verified_at
    # the scratch database is gone again
    scratch = f"{make_url(test_database.url).database}_verify_test"
    admin = create_async_engine(
        make_url(test_database.url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as conn:
            left = await conn.scalar(
                text("SELECT count(*) FROM pg_database WHERE datname = :n"), {"n": scratch}
            )
    finally:
        await admin.dispose()
    assert left == 0

    # a revision other than the noted one is an error, and still cleans up
    wrong = replace(backup.info, revision="0000") if backup.info else None
    with pytest.raises(BackupError, match="restored schema"):
        await asyncio.to_thread(verify_restore, tools, test_database, backup.path, wrong)


async def test_an_unreadable_archive_is_refused(
    tools: PgTools, test_database: DatabaseSettings, tmp_path: Path
) -> None:
    broken = tmp_path / "yamm_test-2026-01-01_000000.dump"
    broken.write_bytes(b"this is not a dump")
    with pytest.raises(BackupError):
        await asyncio.to_thread(verify_listing, tools, test_database, broken)


async def test_backup_api(tools: PgTools, test_database: DatabaseSettings, tmp_path: Path) -> None:
    backup = BackupSettings(state_file=tmp_path / "backup.json")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            backup=backup,
        )
    )
    target = tmp_path / "Sicherungen" / "yamm"
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        body = {"directory": str(target), "keep": 1, "interval_hours": 12, "embeddings": False}
        saved = await client.put("/api/backup/options", json=body)
        assert saved.status_code == 200, saved.text
        assert saved.json()["options"] == body and target.is_dir()  # created
        relative = await client.put("/api/backup/options", json=body | {"directory": "rel"})
        assert relative.status_code == 422

        for _ in range(2):  # keep 1: the second backup replaces the first
            job = (await client.post("/api/backup")).json()
            for _ in range(500):
                job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
                if job["status"] in {"done", "failed"}:
                    break
                await asyncio.sleep(0.02)
            assert job["status"] == "done", job["error"]
            await asyncio.sleep(1.1)  # distinct file names (seconds)
        assert job["result"]["embeddings"] is False and len(job["result"]["deleted"]) == 1

        state = (await client.get("/api/backup")).json()
        assert [b["name"] for b in state["backups"]] == [Path(job["result"]["file"]).name]
        (listed,) = state["backups"]
        assert (listed["yamm_version"], listed["restorable"]) == (__version__, True)
        assert "the schema of this YAMM" in listed["restore_note"]
        # pruning took the JSON file of the first backup along
        files = sorted(p.name for p in target.iterdir())
        assert files == [listed["name"], listed["name"] + ".json"]
        assert state["job"]["id"] == job["id"] and state["persisted"] is True

        dirs = (await client.get("/api/backup/dirs", params={"path": str(tmp_path)})).json()
        assert dirs["path"] == str(tmp_path) and "Sicherungen" in dirs["dirs"]
        missing = str(target / "neu" / "tiefer")
        dirs = (await client.get("/api/backup/dirs", params={"path": missing})).json()
        assert dirs["path"] == str(target)  # nearest existing parent
        relative = await client.get("/api/backup/dirs", params={"path": "Sicherungen"})
        assert relative.status_code == 422
        await app.state.yamm.jobs.wait_idle()

        # test restore of the backup: a job, noted in the list afterwards
        refused = await client.post("/api/backup/verify", params={"name": "../etc/passwd"})
        assert refused.status_code == 404
        job = (await client.post("/api/backup/verify", params={"name": listed["name"]})).json()
        for _ in range(1500):
            job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
            if job["status"] in {"done", "failed"}:
                break
            await asyncio.sleep(0.02)
        assert job["status"] == "done", job["error"]
        assert job["result"]["file"] == listed["name"]
        state = (await client.get("/api/backup")).json()
        assert state["backups"][0]["verified"] == "restore"
        assert state["verify_job"]["id"] == job["id"]
        await app.state.yamm.jobs.wait_idle()
