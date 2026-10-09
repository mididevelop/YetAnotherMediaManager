"""``yamm-reset`` against its own throw-away database (never ``yamm_test`` or ``yamm``)."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import func, insert, select, text

from tests.db import recreate_database, run_async, with_database
from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogCollection
from yamm.backup import BackupError, BackupSettings, find_tools
from yamm.reset import main
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import InstanceLock

RESET_DB = "yamm_reset_test"


@pytest.fixture
def db(test_database: DatabaseSettings) -> DatabaseSettings:
    """A fresh migrated database with a collection and an embedding."""
    settings = run_async(recreate_database(with_database(test_database.url, RESET_DB)))

    async def fill() -> None:
        engine = create_engine(settings)
        try:
            async with engine.begin() as conn:
                await conn.execute(insert(CatalogCollection).values(name="Urlaub", filter={}))
                await conn.execute(
                    insert(ImageEmbedding).values(
                        file_path="/pics/a.jpg", embedding=[0.5] * EMBEDDING_DIM, model_name="cnn"
                    )
                )
        finally:
            await engine.dispose()

    run_async(fill())
    return settings


@pytest.fixture
def conf(db: DatabaseSettings, tmp_path: Path) -> Path:
    """A config file pointing at ``db``, with cache and backups below ``tmp_path``."""
    for database in (RESET_DB, "yamm_other"):  # the reset catalog's and another one's
        thumbs = tmp_path / "cache" / "thumbnails" / database / "0"
        thumbs.mkdir(parents=True)
        (thumbs / "1_256.webp").touch()
    path = tmp_path / "yamm.conf"
    path.write_text(
        f"CacheDir {tmp_path / 'cache'}\n"
        f"<Database>\n    Url {db.url}\n</Database>\n"
        f"<Backup>\n    Dir {tmp_path / 'backups'}\n"
        f"    StateFile {tmp_path / 'backup.json'}\n</Backup>\n"
    )
    return path


def _counts(db: DatabaseSettings) -> tuple[int, int, str | None]:
    """Return (collections, embeddings, alembic revision)."""

    async def count() -> tuple[int, int, str | None]:
        engine = create_engine(db)
        try:
            async with engine.connect() as conn:
                return (
                    await conn.scalar(select(func.count()).select_from(CatalogCollection)) or 0,
                    await conn.scalar(select(func.count()).select_from(ImageEmbedding)) or 0,
                    await conn.scalar(text("SELECT version_num FROM alembic_version")),
                )
        finally:
            await engine.dispose()

    return run_async(count())


def test_reset_keeps_embeddings_by_default(
    db: DatabaseSettings, conf: Path, tmp_path: Path
) -> None:
    revision = _counts(db)[2]
    main(["-c", str(conf), "-y", "--no-backup"])
    assert _counts(db) == (0, 1, revision)
    # its image ids start again: its thumbnails go, other catalogs keep theirs (no --cache)
    cache = tmp_path / "cache" / "thumbnails"
    assert not (cache / RESET_DB).exists()
    assert (cache / "yamm_other" / "0" / "1_256.webp").exists()

    # identities restart: the next collection gets id 1 again
    async def add() -> int | None:
        engine = create_engine(db)
        try:
            async with engine.begin() as conn:
                return await conn.scalar(
                    insert(CatalogCollection)
                    .values(name="Neu", filter={})
                    .returning(CatalogCollection.id)
                )
        finally:
            await engine.dispose()

    assert run_async(add()) == 1


def test_reset_with_embeddings_and_cache(db: DatabaseSettings, conf: Path, tmp_path: Path) -> None:
    revision = _counts(db)[2]
    main(["-c", str(conf), "-y", "--no-backup", "--embeddings", "--cache"])
    assert _counts(db) == (0, 0, revision)  # schema recreated and migrated
    cache = tmp_path / "cache" / "thumbnails"
    assert cache.is_dir() and not list(cache.iterdir())


def test_reset_asks_for_the_database_name(
    db: DatabaseSettings, conf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt: "ja")
    with pytest.raises(SystemExit, match="aborted"):
        main(["-c", str(conf), "--no-backup"])
    assert _counts(db)[:2] == (1, 1)

    monkeypatch.setattr("builtins.input", lambda _prompt: RESET_DB)
    main(["-c", str(conf), "--no-backup"])
    assert _counts(db)[:2] == (0, 1)


def test_reset_refuses_while_a_server_runs(db: DatabaseSettings, conf: Path) -> None:
    async def hold_and_reset() -> None:
        engine = create_engine(db)
        lock = InstanceLock(engine)
        await lock.acquire()
        try:
            with pytest.raises(SystemExit, match="reset refused.*already used by yamm-server"):
                # in a thread: main() runs its own event loop
                await asyncio.to_thread(main, ["-c", str(conf), "-y", "--no-backup"])
        finally:
            await lock.release()
            await engine.dispose()

    run_async(hold_and_reset())
    assert _counts(db)[:2] == (1, 1)


def test_reset_writes_a_safety_backup_first(
    db: DatabaseSettings, conf: Path, tmp_path: Path
) -> None:
    try:
        find_tools(BackupSettings())
    except BackupError as exc:
        pytest.skip(f"no pg_dump: {exc}")
    main(["-c", str(conf), "-y"])
    backups = list((tmp_path / "backups").glob(f"{RESET_DB}-*.dump"))
    assert len(backups) == 1 and backups[0].stat().st_size > 0
    assert _counts(db)[:2] == (0, 1)
