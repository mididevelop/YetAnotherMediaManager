"""Several catalogs on one server: create, list, change, delete, CLI, backup and restore.

All databases here end in ``_test``: the default catalog is ``yamm_cat_test``, new
catalogs get the suffix ``_test`` (``yamm_cat_test_privat_test``). They are dropped
after each test; ``yamm`` and ``yamm_test`` are never touched.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, insert, make_url, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.db import recreate_database, run_async, with_database
from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogCollection
from yamm.backup import (
    BackupError,
    BackupInfo,
    BackupSettings,
    find_tools,
    restore_main,
    write_info,
)
from yamm.catalog_cli import main as catalog_main
from yamm.initdb import migrate_all
from yamm.reset import main as reset_main
from yamm.shared.catalog_profile import CatalogKind, Feature
from yamm.shared.catalogs import (
    PALETTE,
    CatalogError,
    CatalogManager,
    CatalogSettings,
    catalog_database,
)
from yamm.shared.config import load_config
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import InstanceLock

DEFAULT_DB = "yamm_cat_test"
PRIVAT_DB = f"{DEFAULT_DB}_privat_test"


async def _drop_catalogs(url: str) -> None:
    admin = create_async_engine(
        make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as conn:
            names = (
                await conn.execute(
                    text("SELECT datname FROM pg_database WHERE datname LIKE :p"),
                    {"p": f"{DEFAULT_DB}\\_%\\_test"},
                )
            ).scalars()
            for name in list(names):
                await conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()


@pytest.fixture
def settings(test_database: DatabaseSettings, tmp_path: Path) -> Iterator[CatalogSettings]:
    """A fresh default catalog ``yamm_cat_test``; its sibling catalogs are dropped after."""
    url = with_database(test_database.url, DEFAULT_DB)
    run_async(_drop_catalogs(url))
    base = run_async(recreate_database(url))
    yield CatalogSettings(base, state_file=tmp_path / "catalog.json", suffix="_test")
    run_async(_drop_catalogs(url))


@pytest.fixture
def conf(settings: CatalogSettings, tmp_path: Path) -> Path:
    """A config file for the command line tools, matching ``settings``."""
    path = tmp_path / "yamm.conf"
    path.write_text(
        f"CacheDir {tmp_path / 'cache'}\n"
        f"<Database>\n    Url {settings.base.url}\n    CatalogSuffix _test\n"
        f"    CatalogStateFile {settings.state_file}\n</Database>\n"
        f"<Backup>\n    Dir {tmp_path / 'backups'}\n"
        f"    StateFile {tmp_path / 'backup.json'}\n</Backup>\n"
    )
    return path


async def _count(db: DatabaseSettings, model: type) -> int:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(select(func.count()).select_from(model)) or 0
    finally:
        await engine.dispose()


async def _add(db: DatabaseSettings, *rows: object) -> None:
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            for row in rows:
                await conn.execute(row)  # type: ignore[arg-type]
    finally:
        await engine.dispose()


def _embedding(path: str) -> object:
    return insert(ImageEmbedding).values(
        file_path=path, embedding=[0.25] * EMBEDDING_DIM, model_name="cnn"
    )


async def test_create_list_find_change(settings: CatalogSettings) -> None:
    manager = CatalogManager(settings)
    [standard] = await manager.list_catalogs()
    assert (standard.database, standard.name, standard.default) == (DEFAULT_DB, "Standard", True)

    privat = await manager.create("Privat")
    assert (privat.database, privat.name, privat.color) == (PRIVAT_DB, "Privat", PALETTE[0])
    assert not privat.protect_files and privat.created_at is not None
    arbeit = await manager.create("Arbeit", protect_files=True, color="#123456")
    assert arbeit.protect_files and arbeit.color == "#123456"
    names = [c.name for c in await manager.list_catalogs()]
    assert names == ["Standard", "Arbeit", "Privat"]  # default first, then by name
    with pytest.raises(CatalogError, match="exists already"):
        await manager.create("privat")

    for ref in ("Privat", "PRIVAT", "privat", PRIVAT_DB):
        assert (await manager.find(ref)).database == PRIVAT_DB
    with pytest.raises(CatalogError, match="no catalog 'Urlaub'.*Arbeit"):
        await manager.find("Urlaub")

    changed = await manager.update(PRIVAT_DB, name="Familie", color="#ABCDEF", protect_files=True)
    assert (changed.name, changed.color, changed.protect_files) == ("Familie", "#abcdef", True)
    assert not changed.folder_split
    assert (await manager.update(PRIVAT_DB, folder_split=True)).folder_split
    # a catalog not migrated to folder_split yet is still read (option off)
    await _add(
        settings.settings_for(PRIVAT_DB), text("ALTER TABLE catalog_info DROP COLUMN folder_split")
    )
    old = await manager.find(PRIVAT_DB)
    assert (old.name, old.folder_split) == ("Familie", False)
    await _add(
        settings.settings_for(PRIVAT_DB),
        text("ALTER TABLE catalog_info ADD COLUMN folder_split boolean NOT NULL DEFAULT false"),
    )
    hidden = await manager.update(PRIVAT_DB, hidden_dirs=["/mnt/e/archiv/", "/mnt/d/a"])
    assert hidden.hidden_dirs == ("/mnt/d/a", "/mnt/e/archiv")
    assert (await manager.find(PRIVAT_DB)).hidden_dirs == ("/mnt/d/a", "/mnt/e/archiv")
    assert (await manager.update(PRIVAT_DB, hidden_dirs=[])).hidden_dirs == ()
    with pytest.raises(CatalogError, match="absolute"):
        await manager.update(PRIVAT_DB, hidden_dirs=["stuff"])
    variants = await manager.update(PRIVAT_DB, variant_dirs=["/mnt/d/serien/", "/mnt/d/serien"])
    assert (variants.variant_dirs, variants.hidden_dirs) == (("/mnt/d/serien",), ())
    with pytest.raises(CatalogError, match="variant folder must be an absolute"):
        await manager.update(PRIVAT_DB, variant_dirs=["serien"])
    with pytest.raises(CatalogError, match="colour"):
        await manager.update(PRIVAT_DB, color="blau")

    # catalog type: mixed unless chosen; a catalog not migrated to kind reads as mixed
    assert (changed.kind, arbeit.kind) == (CatalogKind.MIXED, CatalogKind.MIXED)
    photo = await manager.update(PRIVAT_DB, kind="photo", folder_split=True)
    assert photo.kind is CatalogKind.PHOTO and Feature.PROMPTS not in photo.features
    assert photo.folder_split  # options stay stored, the type only hides them
    with pytest.raises(CatalogError, match="unknown catalog type 'foo'"):
        await manager.update(PRIVAT_DB, kind="foo")
    generated = await manager.create("KI", kind=CatalogKind.GENERATIVE)
    assert generated.kind is CatalogKind.GENERATIVE
    with pytest.raises(CatalogError, match="unknown catalog type"):
        await manager.create("Falsch", kind="raw")
    assert not await manager.exists(settings.database_name("Falsch"))
    with pytest.raises(IntegrityError):  # the database refuses unknown types, too
        await _add(settings.settings_for(PRIVAT_DB), text("UPDATE catalog_info SET kind = 'foo'"))
    await _add(settings.settings_for(PRIVAT_DB), text("ALTER TABLE catalog_info DROP COLUMN kind"))
    assert (await manager.find(PRIVAT_DB)).kind is CatalogKind.MIXED
    await _add(
        settings.settings_for(PRIVAT_DB),
        text("ALTER TABLE catalog_info ADD COLUMN kind text NOT NULL DEFAULT 'photo'"),
    )
    assert (await manager.find(PRIVAT_DB)).kind is CatalogKind.PHOTO
    with pytest.raises(CatalogError, match="exists already"):
        await manager.update(PRIVAT_DB, name="arbeit")

    # catalogs are separate: data in one is not in the other
    await _add(
        settings.settings_for(PRIVAT_DB), insert(CatalogCollection).values(name="x", filter={})
    )
    assert await _count(settings.settings_for(PRIVAT_DB), CatalogCollection) == 1
    assert await _count(settings.base, CatalogCollection) == 0


async def test_copy_embeddings(settings: CatalogSettings) -> None:
    manager = CatalogManager(settings)
    await _add(settings.base, *(_embedding(f"/pics/{i}.jpg") for i in range(3)))
    privat = await manager.create("Privat")
    await _add(settings.settings_for(privat.database), _embedding("/pics/0.jpg"))
    assert await manager.copy_embeddings(DEFAULT_DB, privat.database) == 2  # 0.jpg existed
    assert await _count(settings.settings_for(privat.database), ImageEmbedding) == 3


async def test_delete(settings: CatalogSettings) -> None:
    manager = CatalogManager(settings)
    privat = await manager.create("Privat")
    settings.set_active(privat.database)
    with pytest.raises(CatalogError, match="default catalog cannot be deleted"):
        await manager.delete(DEFAULT_DB)

    engine = create_engine(settings.settings_for(privat.database))
    lock = InstanceLock(engine)
    await lock.acquire()
    try:
        with pytest.raises(CatalogError, match="in use by yamm-server"):
            await manager.delete(privat.database)
    finally:
        await lock.release()
        await engine.dispose()

    await manager.delete(privat.database)
    assert not await manager.exists(privat.database)
    assert settings.active() == DEFAULT_DB  # the deleted catalog was in use
    assert [c.name for c in await manager.list_catalogs()] == ["Standard"]


def test_command_line(settings: CatalogSettings, conf: Path, capsys: pytest.CaptureFixture) -> None:
    catalog_main(["-c", str(conf), "create", "Privat", "--use", "--protect-files"])
    assert settings.active() == PRIVAT_DB
    catalog_main(["-c", str(conf), "create", "Test", "--kind", "generative"])
    catalog_main(["-c", str(conf), "set", "test", "--name", "Testkatalog", "--color", "#000000"])
    catalog_main(["-c", str(conf), "list"])
    out = capsys.readouterr().out
    assert "* Privat" in out and "Dateischutz" in out and "Testkatalog" in out
    assert "Gemischt" in out and "KI-Bilder" in out
    catalog_main(["-c", str(conf), "set", "Privat", "--kind", "photo"])
    assert "Fotografie" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        catalog_main(["-c", str(conf), "set", "Privat", "--kind", "foo"])

    # the tools work on the catalog in use, --catalog names another one
    config = load_config(conf)
    assert make_url(catalog_database(config).url).database == PRIVAT_DB
    assert make_url(catalog_database(config, "Standard").url).database == DEFAULT_DB
    with pytest.raises(CatalogError):
        catalog_database(config, "Urlaub")

    catalog_main(["-c", str(conf), "use", "Standard"])
    assert settings.active() == DEFAULT_DB
    with pytest.raises(SystemExit, match="cannot be deleted"):
        catalog_main(["-c", str(conf), "delete", "Standard", "-y"])
    catalog_main(["-c", str(conf), "delete", "Testkatalog", "-y", "--no-backup"])
    names = [c.name for c in run_async(CatalogManager(settings).list_catalogs())]
    assert names == ["Standard", "Privat"]

    # yamm-initdb migrates every catalog
    assert set(run_async(migrate_all(config))) == {DEFAULT_DB, PRIVAT_DB}


def test_reset_keeps_name_and_options(settings: CatalogSettings, conf: Path) -> None:
    privat = run_async(
        CatalogManager(settings).create(
            "Privat", protect_files=True, folder_split=True, kind="photo"
        )
    )
    db = settings.settings_for(privat.database)
    run_async(_add(db, _embedding("/pics/a.jpg")))
    reset_main(["-c", str(conf), "--catalog", "Privat", "-y", "--no-backup", "--embeddings"])
    again = run_async(CatalogManager(settings).find("Privat"))
    assert (again.name, again.color, again.protect_files) == ("Privat", privat.color, True)
    assert again.folder_split and again.kind is CatalogKind.PHOTO
    assert run_async(_count(db, ImageEmbedding)) == 0


def test_backup_and_restore_a_deleted_catalog(
    settings: CatalogSettings, conf: Path, tmp_path: Path
) -> None:
    try:
        find_tools(BackupSettings())
    except BackupError as exc:
        pytest.skip(f"no pg_dump: {exc}")
    from yamm.backup import main as backup_main

    manager = CatalogManager(settings)
    privat = run_async(manager.create("Privat"))
    db = settings.settings_for(privat.database)
    run_async(_add(db, insert(CatalogCollection).values(name="Urlaub", filter={})))

    backup_main(["-c", str(conf), "--all"])
    names = sorted(p.name.split("-")[0] for p in (tmp_path / "backups").glob("*.dump"))
    assert names == [DEFAULT_DB, PRIVAT_DB]  # one archive per catalog, named after it

    catalog_main(["-c", str(conf), "delete", "Privat", "-y"])  # with a safety backup
    [archive] = sorted((tmp_path / "backups").glob(f"{PRIVAT_DB}-*.dump"))[-1:]
    assert not run_async(manager.exists(PRIVAT_DB))

    # the archive's name says which catalog it belongs to: it is created again
    restore_main([str(archive), "-c", str(conf), "-y"])
    restored = run_async(manager.find("Privat"))
    assert restored.database == PRIVAT_DB and restored.color == privat.color
    assert run_async(_count(db, CatalogCollection)) == 1

    # a backup of a newer YAMM (schema revision unknown here) is refused
    write_info(archive, BackupInfo("9.0.0", "0123456789ab", PRIVAT_DB))
    with pytest.raises(SystemExit, match="update YAMM first"):
        restore_main([str(archive), "-c", str(conf), "-y"])
