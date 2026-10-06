"""Reset the YAMM database to an empty catalog (``yamm-reset``).

Deletes everything YAMM stores in PostgreSQL: catalog images, tags, collections,
metadata, the list of removed Darktable images, prompts, upscale entries and jobs. The
CNN embeddings of the duplicate finder are kept by default (they belong to the files, not
to the catalog, and take hours to recompute); ``--embeddings`` deletes them too and
recreates the whole schema. Files are never touched (images, sidecars, prompt JSONs,
trash, backups, upscale results); ``--cache`` also empties the thumbnail cache.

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

from yamm.backup import EMBEDDINGS_TABLE, BackupError, BackupSettings, create_backup, find_tools
from yamm.initdb import create_schema
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

#: Alembic's bookkeeping table: emptying it would make the next upgrade fail
VERSION_TABLE = "alembic_version"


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
        emptied = [t for t in tables if t not in {VERSION_TABLE, EMBEDDINGS_TABLE}]
        if emptied:
            names = ", ".join(f'"{t}"' for t in emptied)
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    return emptied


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
            emptied = await reset_database(engine, embeddings=embeddings)
            log.info("emptied %s", ", ".join(emptied) or "nothing")
        finally:
            await lock.release()
    finally:
        await engine.dispose()
    # recreates the schema after --embeddings, otherwise a no-op on an up-to-date database
    await create_schema(db)


def main(argv: list[str] | None = None) -> None:
    """``yamm-reset``: empty the database (a safety backup comes first)."""
    parser = argparse.ArgumentParser(description="Reset the YAMM database to an empty catalog.")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    parser.add_argument(
        "--embeddings", action="store_true", help="also delete the CNN embeddings (default: kept)"
    )
    parser.add_argument("--cache", action="store_true", help="also empty the thumbnail cache")
    parser.add_argument("--no-backup", action="store_true", help="skip the safety backup")
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)
    configure_logging("INFO")

    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

    config = load_config(args.config)
    settings = ThumbnailViewerSettings.from_config(config)
    backups = None if args.no_backup else BackupSettings.from_config(config)
    try:
        asyncio.run(
            _run(settings.database, backups, embeddings=args.embeddings, confirm=not args.yes)
        )
    except InstanceLockedError as exc:
        sys.exit(f"reset refused: {exc}")
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was deleted: {exc} (or use --no-backup)")
    name = make_url(settings.database.url).database
    print(f"database {name!r} reset" + ("" if args.embeddings else " (embeddings kept)"))
    if args.cache:
        print(f"thumbnail cache emptied ({clear_cache(settings.cache_dir)} entries)")
    print("note: a new Darktable import brings back images removed from the catalog before")
