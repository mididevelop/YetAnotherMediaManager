"""``yamm-rename``: rename the catalog files of a folder to one scheme (``specs/umbenennen.md``).

Without ``--apply`` only the preview is shown (old → new, works next to a running server);
with ``--apply`` the server must be stopped (the instance lock is taken) and a safety
backup comes first.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.name_tagger.names import any_names, refresh
from yamm.apps.thumbnail_viewer.renaming import (
    RenameError,
    RenameOptions,
    RenamePlan,
    plan_rename,
    run_rename,
)
from yamm.backup import BackupError, BackupSettings, create_backup, database_of, find_tools
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.catalogs import CatalogError, add_catalog_argument, catalog_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging


def _show(plan: RenamePlan, *, as_json: bool, everything: bool) -> None:
    rows = [r for r in plan.rows if everything or r.changes or r.problem]
    if as_json:
        print(
            json.dumps(
                [
                    {
                        "image_id": r.image_id,
                        "folder": r.folder,
                        "old": r.old,
                        "new": r.new,
                        "reasons": r.reasons,
                        "problem": r.problem,
                    }
                    for r in rows
                ],
                ensure_ascii=False,
                indent=1,
            )
        )
        return
    folder = None
    for row in rows:
        if row.folder != folder:
            folder = row.folder
            print(f"{folder}/")
        mark = f"  !{row.problem}" if row.problem else f"  [{', '.join(row.reasons)}]"
        print(f"  {row.old} → {row.new}{mark}")
    changes = sum(r.changes for r in plan.rows)
    problems = sum(r.problem is not None for r in plan.rows)
    print(
        f"{len(plan.rows)} Bilder, {changes} werden umbenannt ({plan.files} Dateien mit "
        f"Begleitdateien), {problems} Probleme",
        file=sys.stderr,
    )


async def _main(
    db: DatabaseSettings,
    backups: BackupSettings | None,
    directory: Path,
    recursive: bool,
    options: RenameOptions,
    *,
    apply: bool,
    as_json: bool,
    everything: bool,
    confirm: bool,
) -> None:
    engine = create_engine(db)
    lock = InstanceLock(engine)
    try:
        catalog = await read_catalog(engine, database_of(db), default=False)
        if apply and catalog is not None and catalog.protect_files:
            sys.exit("rename refused: the catalog protects its files")
        if apply:
            await lock.acquire()
        try:
            factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
            async with factory() as session:
                plan = await plan_rename(
                    session, directory=directory, recursive=recursive, options=options
                )
            _show(plan, as_json=as_json, everything=everything)
            if not apply:
                return
            if confirm:
                answer = await asyncio.to_thread(input, "So umbenennen? [j/N] ")
                if answer.strip().lower() not in {"j", "ja", "y", "yes"}:
                    sys.exit("abgebrochen")
            if backups is not None:
                safety = await asyncio.to_thread(
                    create_backup, find_tools(backups), db, backups.options().directory
                )
                print(f"safety backup of the current state: {safety.path}", file=sys.stderr)
            if catalog is not None and has_feature(catalog, Feature.NAME_TAGS):
                async with factory() as session:
                    in_use = await any_names(session)
                if in_use:  # the tags the old names give, before they are gone
                    await refresh(factory)
            async with factory() as session:  # plan again: the tags may name more now
                plan = await plan_rename(
                    session, directory=directory, recursive=recursive, options=options
                )
            progress = await run_rename(factory, plan)
            for failure in progress.failed:
                print(f"failed (renamed back): {failure}", file=sys.stderr)
            print(
                f"erledigt: {progress.files} Dateien umbenannt, Lauf {progress.run_id}",
                file=sys.stderr,
            )
        finally:
            if apply:
                await lock.release()
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-rename``: show or carry out the new names of the catalog files of a folder."""
    parser = argparse.ArgumentParser(
        description="Rename the catalog files of a folder to one scheme of names "
        "(lower case, _ between words, no hashes or post ids, -001 for equal names). "
        "Without --apply only the preview is shown."
    )
    parser.add_argument("dir", type=Path, help="the folder")
    parser.add_argument("-r", "--recursive", action="store_true", help="with its sub-folders")
    parser.add_argument("--keep-post-ids", action="store_true", help="keep post ids at the end")
    parser.add_argument("--keep-hashes", action="store_true", help="keep md5 and other hashes")
    parser.add_argument("--apply", action="store_true", help="rename (server stopped)")
    parser.add_argument("--json", action="store_true", help="the preview as JSON")
    parser.add_argument("--all", action="store_true", help="show unchanged names too")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument("--no-backup", action="store_true", help="skip the safety backup")
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)
    configure_logging("WARNING")
    config = load_config(args.config)
    try:
        database = catalog_database(config, args.catalog)
    except CatalogError as exc:
        sys.exit(str(exc))
    backups = None if args.no_backup or not args.apply else BackupSettings.from_config(config)
    options = RenameOptions(drop_post_ids=not args.keep_post_ids, drop_hashes=not args.keep_hashes)
    try:
        asyncio.run(
            _main(
                database,
                backups,
                args.dir.expanduser().absolute(),
                args.recursive,
                options,
                apply=args.apply,
                as_json=args.json,
                everything=args.all,
                confirm=not args.yes,
            )
        )
    except InstanceLockedError as exc:
        sys.exit(f"rename refused, stop the server first: {exc}")
    except RenameError as exc:
        sys.exit(f"rename refused: {exc}")
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was changed: {exc} (or use --no-backup)")
