"""Move the paths of a folder in the catalog (``yamm-relocate OLD NEW``).

The catalog stores absolute paths. When images move to another folder or drive, or the
catalog moves to a computer that mounts them elsewhere, the paths are rewritten here,
keeping every rating, tag and edit: catalog images (incl. upscaled originals), the
list of removed Darktable images, prompts, CNN embeddings, upscale results and the
folder of saved collections. Files are never touched and the thumbnails stay valid
(they belong to the image id).

``OLD`` matches whole path components (``/a/b`` moves ``/a/b/c.jpg``, not
``/a/bc.jpg``). Where the new path is already taken, the rows of the old path give way
for prompts, embeddings and upscale results (they describe the same file); catalog
images are never merged: the move is refused. Afterwards the ``missing`` flag of the
moved images says whether their file is found at the new place; if none is found the
move is refused unless forced (a typo would otherwise mark everything missing).

The server must be stopped (the instance lock is taken) and a safety backup comes first;
``--dry-run`` only shows what would move and also works next to a running server.
"""

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import ColumnElement, String, case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute, aliased

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.prompt_manager.importer import link_folder
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer.models import CatalogCollection, CatalogImage, CatalogRemoved
from yamm.apps.upscaler.models import UpscaleResult
from yamm.backup import BackupError, BackupSettings, create_backup, find_tools
from yamm.shared.catalogs import CatalogError, add_catalog_argument, catalog_database
from yamm.shared.config import config_path, load_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

_CHUNK = 1000

type Column = InstrumentedAttribute[str] | InstrumentedAttribute[str | None]


class RelocateError(ValueError):
    """The folders cannot be moved (invalid, overlapping or the result would clash)."""


@dataclass(frozen=True, slots=True)
class RelocateReport:
    """What was (or, in a dry run, would be) moved."""

    old: str
    new: str
    images: int
    #: moved images whose file exists at the new place
    found: int
    removed: int
    prompts: int
    embeddings: int
    upscales: int
    collections: int
    #: rows of the old path dropped because the new path already had one
    replaced: int


def normalise(folder: str) -> str:
    """Return ``folder`` as absolute POSIX path without trailing slash."""
    path = PurePosixPath(folder.strip())
    if not path.is_absolute():
        raise RelocateError(f"not an absolute folder: {folder!r}")
    return str(path)


def moved_path(path: str, old: str, new: str) -> str | None:
    """Return ``path`` moved from ``old`` to ``new``, ``None`` if it is not below ``old``."""
    if path == old:
        return new
    if path.startswith(old + "/"):
        return new + path[len(old) :]
    return None


def _under(column: Column, old: str) -> ColumnElement[bool]:
    return or_(column == old, column.startswith(old + "/", autoescape=True))


def _moved(column: Column, old: str, new: str) -> ColumnElement[str]:
    """Return the SQL of :func:`moved_path` (unchanged outside ``old``)."""
    rest = func.substr(column, len(old) + 1)
    return case((_under(column, old), func.concat(new, rest)), else_=column).cast(String)


async def _move(
    session: AsyncSession, model: Any, columns: list[Column], old: str, new: str
) -> int:
    """Rewrite ``columns`` of the rows of ``model`` below ``old``; return the rows changed."""
    result = await session.execute(
        update(model)
        .where(or_(*(_under(c, old) for c in columns)))
        .values({c.key: _moved(c, old, new) for c in columns})
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


async def _drop_clashes(session: AsyncSession, model: Any, key: Column, old: str, new: str) -> int:
    """Delete rows below ``old`` whose moved ``key`` (unique) already exists."""
    other = aliased(model)
    clash = select(getattr(other, key.key)).where(
        getattr(other, key.key) == _moved(key, old, new), ~_under(getattr(other, key.key), old)
    )
    result = await session.execute(
        delete(model)
        .where(_under(key, old), clash.exists())
        .execution_options(synchronize_session=False)
    )
    return result.rowcount or 0


async def _image_clashes(session: AsyncSession, old: str, new: str) -> int:
    other = aliased(CatalogImage)
    return (
        await session.scalar(
            select(func.count())
            .select_from(CatalogImage)
            .join(other, other.path == _moved(CatalogImage.path, old, new))
            .where(_under(CatalogImage.path, old), ~_under(other.path, old))
        )
        or 0
    )


def _move_filter(data: dict[str, Any], old: str, new: str) -> dict[str, Any] | None:
    """Return a collection filter with moved ``folder`` / ``paths``, ``None`` if unchanged."""
    changed = dict(data)
    folder = data.get("folder")
    if isinstance(folder, str) and (moved := moved_path(folder, old, new)) is not None:
        changed["folder"] = moved
    paths = data.get("paths")
    if isinstance(paths, list):
        changed["paths"] = [
            moved_path(p, old, new) or p if isinstance(p, str) else p for p in paths
        ]
    return changed if changed != data else None


def _existing(paths: list[str]) -> set[str]:
    """Return the paths that are files (blocking)."""
    return {p for p in paths if os.path.isfile(p)}


async def relocate(
    session: AsyncSession, old: str, new: str, *, force: bool = False
) -> RelocateReport:
    """Move every stored path below ``old`` to ``new`` (the caller commits or rolls back).

    Raises :class:`RelocateError` if the folders overlap, a moved image would take the
    path of another catalog image, or no moved image file exists at the new place
    (unless ``force``).
    """
    old, new = normalise(old), normalise(new)
    if "/" in {old, new}:
        raise RelocateError("the root folder / cannot be moved or be the target")
    if moved_path(new, old, old) is not None or moved_path(old, new, new) is not None:
        raise RelocateError(f"{old} and {new} overlap; move to a folder outside of it")
    if clashes := await _image_clashes(session, old, new):
        raise RelocateError(
            f"{clashes} images would take the path of another catalog image below {new} "
            "(that folder was imported already; remove those images from the catalog first)"
        )

    paths = list(
        await session.scalars(select(CatalogImage.path).where(_under(CatalogImage.path, old)))
    )
    targets = [moved_path(p, old, new) or p for p in paths]
    found = await asyncio.to_thread(_existing, targets)
    if paths and not found and not force:
        raise RelocateError(
            f"none of the {len(paths)} images is found below {new} "
            "(check the folder or mount; --force moves anyway)"
        )

    if paths:  # the moved images are missing unless their file is at the new place
        await session.execute(
            update(CatalogImage)
            .where(_under(CatalogImage.path, old))
            .values(missing=True)
            .execution_options(synchronize_session=False)
        )
        there = [p for p, t in zip(paths, targets, strict=True) if t in found]
        for start in range(0, len(there), _CHUNK):
            await session.execute(
                update(CatalogImage)
                .where(CatalogImage.path.in_(there[start : start + _CHUNK]))
                .values(missing=False)
                .execution_options(synchronize_session=False)
            )
    images = await _move(
        session,
        CatalogImage,
        [
            CatalogImage.path,
            CatalogImage.folder,
            CatalogImage.source_path,
            CatalogImage.original_path,
        ],
        old,
        new,
    )
    removed = await _move(session, CatalogRemoved, [CatalogRemoved.path], old, new)

    replaced = await _drop_clashes(session, Prompt, Prompt.source_path, old, new)
    prompt_folders = set(
        await session.scalars(select(Prompt.folder).where(_under(Prompt.folder, old)).distinct())
    )
    prompts = await _move(session, Prompt, [Prompt.source_path, Prompt.folder], old, new)
    if replaced:  # prompts of the old path gave way: link the images to the remaining ones
        for folder in prompt_folders:
            await link_folder(session, Path(moved_path(folder, old, new) or folder))

    replaced += await _drop_clashes(session, ImageEmbedding, ImageEmbedding.file_path, old, new)
    embeddings = await _move(session, ImageEmbedding, [ImageEmbedding.file_path], old, new)
    replaced += await _drop_clashes(session, UpscaleResult, UpscaleResult.output_path, old, new)
    upscales = await _move(
        session, UpscaleResult, [UpscaleResult.source_path, UpscaleResult.output_path], old, new
    )

    collections = 0
    for collection in await session.scalars(select(CatalogCollection)):
        if (moved := _move_filter(collection.filter, old, new)) is not None:
            collection.filter = moved
            collections += 1
    await session.flush()

    report = RelocateReport(
        old=old,
        new=new,
        images=images,
        found=len(found),
        removed=removed,
        prompts=prompts,
        embeddings=embeddings,
        upscales=upscales,
        collections=collections,
        replaced=replaced,
    )
    log.info("relocate: %s", report)
    return report


def _describe(report: RelocateReport) -> str:
    missing = report.images - report.found
    lines = [
        f"{report.old} → {report.new}",
        f"  Bilder:          {report.images} ({report.found} gefunden, {missing} fehlen)",
        f"  Prompts:         {report.prompts}",
        f"  Embeddings:      {report.embeddings}",
        f"  Hochskaliert:    {report.upscales}",
        f"  Entfernte Bilder (Darktable): {report.removed}",
        f"  Sammlungen:      {report.collections}",
    ]
    if report.replaced:
        lines.append(f"  ersetzt (neuer Pfad hatte schon einen Eintrag): {report.replaced}")
    return "\n".join(lines)


async def _run(
    db: DatabaseSettings,
    backups: BackupSettings | None,
    old: str,
    new: str,
    *,
    dry_run: bool,
    force: bool,
    confirm: bool,
) -> RelocateReport:
    engine = create_engine(db)
    lock = InstanceLock(engine)
    try:
        if not dry_run:  # a dry run rolls back, so it works next to a running server
            await lock.acquire()
        try:
            factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
            async with factory() as session:  # first a dry run: show what would happen
                report = await relocate(session, old, new, force=force)
                await session.rollback()
            print(_describe(report))
            if dry_run:
                print("(Probelauf, nichts geändert)")
                return report
            if confirm:
                answer = await asyncio.to_thread(input, "Pfade so umschreiben? [j/N] ")
                if answer.strip().lower() not in {"j", "ja", "y", "yes"}:
                    sys.exit("abgebrochen")
            if backups is not None:
                tools = find_tools(backups)
                safety = await asyncio.to_thread(
                    create_backup, tools, db, backups.options().directory
                )
                print(f"safety backup of the current state: {safety.path}")
            async with factory() as session:
                report = await relocate(session, old, new, force=force)
                await session.commit()
            print("umgeschrieben.")
            return report
        finally:
            if not dry_run:
                await lock.release()
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    """``yamm-relocate``: move the catalog paths of a folder (server stopped)."""
    parser = argparse.ArgumentParser(
        description="Move the paths of a folder in the catalog, keeping all YAMM data."
    )
    parser.add_argument("old", help="folder as stored in the catalog, e.g. /mnt/d/Bilder")
    parser.add_argument("new", help="where it is now, e.g. /daten/Bilder")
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

    config = load_config(args.config)
    try:
        database = catalog_database(config, args.catalog)
    except CatalogError as exc:
        sys.exit(str(exc))
    backups = None if args.no_backup or args.dry_run else BackupSettings.from_config(config)
    try:
        asyncio.run(
            _run(
                database,
                backups,
                args.old,
                args.new,
                dry_run=args.dry_run,
                force=args.force,
                confirm=not args.yes,
            )
        )
    except InstanceLockedError as exc:
        sys.exit(f"relocate refused, stop the server first: {exc}")
    except RelocateError as exc:
        sys.exit(f"relocate refused: {exc}")
    except BackupError as exc:
        sys.exit(f"safety backup failed, nothing was changed: {exc} (or use --no-backup)")
