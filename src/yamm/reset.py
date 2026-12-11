"""Reset the YAMM database to an empty catalog (``yamm-reset``).

Deletes everything YAMM stores in a catalog's database: images, tags, collections,
metadata, the list of removed Darktable images, prompts, upscale entries and jobs (the
catalog keeps its name, colour and options). The
CNN embeddings of the duplicate finder are kept by default (they belong to the files, not
to the catalog, and take hours to recompute); ``--embeddings`` deletes them too and
recreates the whole schema. The semantic search's embeddings belong to the catalog
images and are always deleted with them. Files are never touched (images, sidecars, prompt JSONs,
trash, backups, upscale results). The catalog's thumbnails are deleted with it;
``--cache`` empties the whole thumbnail cache (all catalogs and the folder view).

The server must be stopped: the reset takes the instance lock itself, so no server can
start while it runs. A safety backup of the current state comes first, so a reset can be
undone with ``yamm-restore``.
"""

import argparse
import asyncio
import shutil
import sys
from pathlib import Path

from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm.backup import (
    EMBEDDINGS_TABLE,
    BackupError,
    BackupSettings,
    create_backup,
    database_of,
    find_tools,
)
from yamm.initdb import create_schema
from yamm.shared.catalogs import CatalogError, add_catalog_argument, catalog_database
from yamm.shared.cli import friendly_errors
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import analyze_database
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

#: Alembic's bookkeeping table: emptying it would make the next upgrade fail
VERSION_TABLE = "alembic_version"
#: name, colour and options of the catalog: kept by every reset
INFO_TABLE = "catalog_info"
INFO_COLUMNS = (
    "name",
    "color",
    "kind",
    "protect_files",
    "folder_split",
    "hotfolder",
    "folder_limit",
    "created_at",
)


async def _tables(engine: AsyncEngine) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        )
        return list(rows.scalars())


async def reset_database(engine: AsyncEngine, *, embeddings: bool = False) -> list[str]:
    """Empty the database of ``engine``; return the tables emptied (or dropped).

    Without ``embeddings`` all tables except the embeddings are truncated (identities
    restart at 1). With ``embeddings`` the schema ``public`` is dropped and recreated; the
    caller migrates it to ``head`` afterwards.
    """
    tables = await _tables(engine)
    async with engine.begin() as conn:
        if embeddings:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            return tables
        emptied = [t for t in tables if t not in {VERSION_TABLE, EMBEDDINGS_TABLE, INFO_TABLE}]
        if emptied:
            names = ", ".join(f'"{t}"' for t in emptied)
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    return emptied


async def read_info(engine: AsyncEngine) -> dict[str, object] | None:
    """Return the row of ``catalog_info`` (``None``: no such table yet)."""
    if INFO_TABLE not in await _tables(engine):
        return None
    async with engine.connect() as conn:
        present = set(
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = :t"
                    ),
                    {"t": INFO_TABLE},
                )
            ).scalars()
        )
        # columns of later migrations may be missing in a catalog not migrated yet
        columns = [c for c in INFO_COLUMNS if c in present]
        query = text(f"SELECT {', '.join(columns)} FROM {INFO_TABLE}")
        row = (await conn.execute(query)).mappings().first()
    return dict(row) if row else None


async def write_info(engine: AsyncEngine, info: dict[str, object]) -> None:
    """Put a row read by :func:`read_info` back (after the schema was recreated)."""
    sets = ", ".join(f"{column} = :{column}" for column in info)
    async with engine.begin() as conn:
        await conn.execute(text(f"UPDATE {INFO_TABLE} SET {sets} WHERE id = 1"), info)


def clear_cache(cache_dir: Path) -> int:
    """Delete the thumbnail cache's contents; return the number of entries removed."""
    if not cache_dir.is_dir():
        return 0
    entries = list(cache_dir.iterdir())
    for entry in entries:
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    return len(entries)


async def _run(
    db: DatabaseSettings,
    backups: BackupSettings | None,
    *,
    embeddings: bool,
    confirm: bool,
) -> None:
    engine = create_engine(db)
    lock = InstanceLock(engine)
    try:
        await lock.acquire()
        try:
            name = make_url(db.url).database
            if confirm:
                what = "everything incl. embeddings" if embeddings else "all but the embeddings"
                answer = await asyncio.to_thread(
                    input,
                    f"Delete {what} in database {name!r}? Type the database name to confirm: ",
                )
                if answer.strip() != name:
                    sys.exit("aborted")
            if backups is not None:
                tools = find_tools(backups)
                directory = backups.options().directory
                safety = await asyncio.to_thread(create_backup, tools, db, directory)
                print(f"safety backup of the current state: {safety.path}")
            info = await read_info(engine)
            emptied = await reset_database(engine, embeddings=embeddings)
            log.info("emptied %s", ", ".join(emptied) or "nothing")
            # recreates the schema after --embeddings, else a no-op on an up-to-date database
            await create_schema(db)
            if embeddings and info is not None:
                await write_info(engine, info)
            await analyze_database(engine)
        finally:
            await lock.release()
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-reset``: empty the database (a safety backup comes first)."""
    parser = argparse.ArgumentParser(description="Reset the YAMM database to an empty catalog.")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument(
        "--embeddings", action="store_true", help="also delete the CNN embeddings (default: kept)"
    )
    parser.add_argument(
        "--cache", action="store_true", help="empty the whole thumbnail cache (all catalogs)"
    )
    parser.add_argument("--no-backup", action="store_true", help="skip the safety backup")
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)
    configure_logging("INFO")

    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
    from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_catalog

    config = load_config(args.config)
    try:
        database = catalog_database(config, args.catalog)
    except CatalogError as exc:
        sys.exit(str(exc))
    settings = ThumbnailViewerSettings.from_config(config)
    backups = None if args.no_backup else BackupSettings.from_config(config)
    try:
        asyncio.run(_run(database, backups, embeddings=args.embeddings, confirm=not args.yes))
    except InstanceLockedError as exc:
        sys.exit(f"reset refused: {exc}")
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was deleted: {exc} (or use --no-backup)")
    name = make_url(database.url).database
    print(f"database {name!r} reset" + ("" if args.embeddings else " (embeddings kept)"))
    if args.cache:
        print(f"thumbnail cache emptied ({clear_cache(settings.cache_dir)} entries)")
    else:
        # image ids start again: thumbnails of the old ones would mislead
        drop_catalog(settings.cache_dir, database_of(database))
        print(f"thumbnails of {name!r} deleted")
    print("note: a new Darktable import brings back images removed from the catalog before")
