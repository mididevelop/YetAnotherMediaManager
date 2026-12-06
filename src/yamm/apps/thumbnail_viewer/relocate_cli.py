"""``yamm-relocate``: move catalog paths, or folders and image files with their paths.

Without ``--move`` the stored paths of a folder are rewritten (:func:`.relocate.relocate`);
with ``--move SOURCE... TARGET`` the folders or image files are moved on disk first
(:mod:`.moving`). Either way the server must be stopped (the instance lock is taken),
a safety backup comes first and ``--dry-run`` only shows what would happen.
"""

import argparse
import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.moving import Move, MoveError, plan_moves, preview, run_moves
from yamm.apps.thumbnail_viewer.relocate import RelocateError, RelocateReport, relocate
from yamm.backup import BackupError, BackupSettings, create_backup, database_of, find_tools
from yamm.shared.catalogs import CatalogError, add_catalog_argument, catalog_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging
from yamm.shared.media import roots_from_config


def _describe(report: RelocateReport, *, found: bool = True) -> str:
    missing = report.images - report.found
    images = (
        f"{report.images} ({report.found} gefunden, {missing} fehlen)" if found else report.images
    )
    lines = [
        f"{report.old} → {report.new}",
        f"  Bilder:          {images}",
        f"  Prompts:         {report.prompts}",
        f"  Embeddings:      {report.embeddings}",
        f"  Hochskaliert:    {report.upscales}",
        f"  Entfernte Bilder: {report.removed}",
        f"  Sammlungen:      {report.collections}",
    ]
    if report.replaced:
        lines.append(f"  ersetzt (neuer Pfad hatte schon einen Eintrag): {report.replaced}")
    return "\n".join(lines)


type _Step = Callable[[async_sessionmaker[AsyncSession]], Awaitable[list[RelocateReport]]]


async def _run(
    db: DatabaseSettings,
    backups: BackupSettings | None,
    plan: _Step,
    apply: _Step,
    *,
    dry_run: bool,
    confirm: bool,
    question: str,
    found: bool = True,
) -> list[RelocateReport]:
    """Show ``plan`` (rolled back), then ask, back up and ``apply`` under the instance lock."""
    engine = create_engine(db)
    lock = InstanceLock(engine)
    try:
        if not dry_run:  # a dry run rolls back, so it works next to a running server
            await lock.acquire()
        try:
            factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
            reports = await plan(factory)
            print("\n".join(_describe(r, found=found) for r in reports))
            if dry_run:
                print("(Probelauf, nichts geändert)")
                return reports
            if confirm:
                answer = await asyncio.to_thread(input, f"{question} [j/N] ")
                if answer.strip().lower() not in {"j", "ja", "y", "yes"}:
                    sys.exit("abgebrochen")
            if backups is not None:
                tools = find_tools(backups)
                safety = await asyncio.to_thread(
                    create_backup, tools, db, backups.options().directory
                )
                print(f"safety backup of the current state: {safety.path}")
            reports = await apply(factory)
            await analyze_changed(engine)
            print("erledigt.")
            return reports
        finally:
            if not dry_run:
                await lock.release()
    finally:
        await engine.dispose()


def _relocate_steps(old: str, new: str, *, force: bool) -> tuple[_Step, _Step]:
    async def plan(factory: async_sessionmaker[AsyncSession]) -> list[RelocateReport]:
        async with factory() as session:
            report = await relocate(session, old, new, force=force)
            await session.rollback()
        return [report]

    async def apply(factory: async_sessionmaker[AsyncSession]) -> list[RelocateReport]:
        async with factory() as session:
            report = await relocate(session, old, new, force=force)
            await session.commit()
        return [report]

    return plan, apply


async def _protected(db: DatabaseSettings) -> bool:
    """Whether the catalog of ``db`` protects its files (no moving them)."""
    engine = create_engine(db)
    try:
        catalog = await read_catalog(engine, database_of(db), default=False)
    finally:
        await engine.dispose()
    return catalog is not None and catalog.protect_files


def _root_hints(moves: list[Move], roots: tuple[Path, ...]) -> list[str]:
    """Remind of ``<Media> Root`` and the mounts when a moved folder is or holds a root."""
    hints = []
    for move in moves:
        for root in roots:
            if root == move.source or root.is_relative_to(move.source):
                hints.append(
                    f"note: media root {root} moved; update <Media> Root (and the mount in "
                    "docker-compose.override.yml)"
                )
        if not any(move.target.is_relative_to(root) for root in roots):
            hints.append(f"note: {move.target} is outside every media root (Ordner tab)")
    return hints


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-relocate``: move the catalog paths of a folder (server stopped)."""
    parser = argparse.ArgumentParser(
        description="Move the paths of a folder in the catalog, keeping all YAMM data. "
        "With --move the folders or image files are moved on disk first (like mv)."
    )
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="OLD NEW: folder as stored in the catalog and where it is now; "
        "with --move: SOURCE... TARGET",
    )
    parser.add_argument(
        "-m",
        "--move",
        action="store_true",
        help="move or rename folders / image files on disk, then in the catalog",
    )
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument("-n", "--dry-run", action="store_true", help="only show what would move")
    parser.add_argument(
        "--force", action="store_true", help="move even if no image is found at the new place"
    )
    parser.add_argument("--no-backup", action="store_true", help="skip the safety backup")
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args(argv)
    configure_logging("WARNING")
    if len(args.paths) < 2 or (not args.move and len(args.paths) != 2):
        parser.error("give OLD NEW, or with --move SOURCE... TARGET")

    config = load_config(args.config)
    try:
        database = catalog_database(config, args.catalog)
    except CatalogError as exc:
        sys.exit(str(exc))
    backups = None if args.no_backup or args.dry_run else BackupSettings.from_config(config)
    hints: list[str] = []
    try:
        if args.move:
            if asyncio.run(_protected(database)):
                sys.exit("move refused: the catalog protects its files")
            moves = plan_moves([Path(p) for p in args.paths[:-1]], Path(args.paths[-1]))
            for move in moves:
                for source, target in [*([move.partner] if move.partner else []), *move.sidecars]:
                    print(f"  mit: {source.name} → {target.parent}")
            plan: _Step = lambda factory: preview(factory, moves)  # noqa: E731
            apply: _Step = lambda factory: run_moves(factory, moves)  # noqa: E731
            hints = _root_hints(moves, roots_from_config(config, "ThumbnailViewer"))
            question, found = "So verschieben?", False
        else:
            plan, apply = _relocate_steps(*args.paths, force=args.force)
            question, found = "Pfade so umschreiben?", True
        asyncio.run(
            _run(
                database,
                backups,
                plan,
                apply,
                dry_run=args.dry_run,
                confirm=not args.yes,
                question=question,
                found=found,
            )
        )
    except InstanceLockedError as exc:
        sys.exit(f"relocate refused, stop the server first: {exc}")
    except (RelocateError, MoveError) as exc:
        sys.exit(f"relocate refused: {exc}")
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was changed: {exc} (or use --no-backup)")
    except OSError as exc:
        sys.exit(f"move failed (moved back): {exc}")
    for hint in hints:
        print(hint)
