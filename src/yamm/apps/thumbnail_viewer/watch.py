"""Folder watch: folders checked regularly for new images, which are then imported.

A check lists the images below each watched folder (without the PNG/WebP variants of an
export set) and compares them with the catalog. New are files that are neither catalog
images nor originals of upscaled ones, were not removed from the catalog in YAMM
(``catalog_removed_files``; an explicit folder import brings them back) and have not
changed for :data:`SETTLE_SECONDS`, so an image still being written waits for the next
check. Importing them is left to the caller (a folder import job with ``files``).

With the catalog option ``hotfolder`` a watched folder named ``hotfolder`` is checked for
archives and images to sort instead (:mod:`.hotfolder`), and nothing below a hotfolder
is imported where it lies.
"""

import asyncio
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select, union
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.hotfolder import in_hotfolder, is_hotfolder, pending
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogRemovedFile, CatalogWatchFolder
from yamm.shared.export_sets import drop_variants
from yamm.shared.files import iter_media
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: files changed more recently are left for the next check (still being written)
SETTLE_SECONDS = 60


class WatchError(ValueError):
    """A folder cannot be watched (e.g. a watched folder above it covers it already)."""


@dataclass(frozen=True, slots=True)
class FolderCheck:
    """New images of one watched folder (``error``: the folder could not be read)."""

    folder: Path
    recursive: bool
    new: list[Path] = field(default_factory=list)
    error: str | None = None
    #: a hotfolder: ``new`` are archives and images to sort into the numbered folders
    hot: bool = False


def _covers(parent: CatalogWatchFolder, path: Path) -> bool:
    """Whether the watched ``parent`` already includes ``path``."""
    own = Path(parent.path)
    return own == path or (parent.recursive and path.is_relative_to(own))


async def list_watch_folders(session: AsyncSession) -> list[CatalogWatchFolder]:
    """Return the watched folders, ordered by path."""
    return list(await session.scalars(select(CatalogWatchFolder).order_by(CatalogWatchFolder.path)))


async def add_watch_folder(
    session: AsyncSession, folder: Path, *, recursive: bool = True
) -> CatalogWatchFolder:
    """Watch ``folder`` (or change whether its sub-folders count).

    Watched folders below a recursive one are dropped, as it covers them; a folder
    covered by another one is refused with :class:`WatchError`.
    """
    watched = await list_watch_folders(session)
    for other in watched:
        if Path(other.path) != folder and _covers(other, folder):
            raise WatchError(f"{folder} is watched already with {other.path}")
    entry = next((w for w in watched if Path(w.path) == folder), None)
    if entry is None:
        entry = CatalogWatchFolder(path=str(folder), recursive=recursive)
        session.add(entry)
    entry.recursive = recursive
    if recursive:
        for other in watched:
            if other is not entry and Path(other.path).is_relative_to(folder):
                await session.delete(other)
    await session.commit()
    await session.refresh(entry)
    return entry


async def remove_watch_folder(session: AsyncSession, watch_id: int) -> bool:
    """Stop watching a folder (its images stay); false if it is unknown."""
    result = await session.execute(
        delete(CatalogWatchFolder).where(CatalogWatchFolder.id == watch_id)
    )
    await session.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


async def _known_paths(session: AsyncSession, folder: Path) -> set[str]:
    """Paths below ``folder`` the watch must not import.

    Catalog images, upscaled originals, the JPEGs of RAW+JPEG pairs and removed files.
    """
    prefix = f"{folder}/"
    rows = await session.scalars(
        union(
            select(CatalogImage.path).where(CatalogImage.path.startswith(prefix, autoescape=True)),
            select(CatalogImage.original_path).where(
                CatalogImage.original_path.startswith(prefix, autoescape=True)
            ),
            select(CatalogImage.companion_path).where(
                CatalogImage.companion_path.startswith(prefix, autoescape=True)
            ),
            select(CatalogRemovedFile.path).where(
                CatalogRemovedFile.path.startswith(prefix, autoescape=True)
            ),
        )
    )
    return {path for path in rows if path is not None}


def new_files(
    folder: Path,
    known: set[str],
    *,
    recursive: bool = True,
    skip: tuple[Path, ...] = (),
    settle: float = SETTLE_SECONDS,
    hotfolders: bool = False,
    raw: bool = False,
) -> list[Path]:
    """Images below ``folder`` not in ``known`` and older than ``settle`` seconds (blocking).

    Files below one of ``skip`` (e.g. the trash folder), and with ``hotfolders`` files
    below a hotfolder, are left out. Camera RAW files count only with ``raw`` (else they
    would be found again at every check without ever being imported).
    """
    files, _ = drop_variants(iter_media(folder, recursive=recursive, raw=raw))
    limit = time.time() - settle
    found = []
    for path in files:
        if str(path) in known or any(path.is_relative_to(s) for s in skip):
            continue
        if hotfolders and in_hotfolder(path):
            continue
        try:
            if path.stat().st_mtime <= limit:
                found.append(path)
        except OSError:
            continue  # vanished meanwhile
    return found


async def check_folders(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    skip: tuple[Path, ...] = (),
    settle: float = SETTLE_SECONDS,
    hotfolders: bool = False,
    raw: bool = False,
) -> list[FolderCheck]:
    """Look for new images in every watched folder and note the outcome on each.

    With ``hotfolders`` a hotfolder is checked for archives and images to sort; with
    ``raw`` camera RAW files count as images (:func:`new_files`).
    """
    checks = []
    async with session_factory() as session:
        for entry in await list_watch_folders(session):
            folder = Path(entry.path)
            try:
                if not await asyncio.to_thread(folder.is_dir):
                    raise FileNotFoundError(f"folder not reachable: {folder}")
                if hotfolders and is_hotfolder(folder):
                    ready = await asyncio.to_thread(pending, folder, settle)
                    check = FolderCheck(folder, entry.recursive, ready, hot=True)
                else:
                    known = await _known_paths(session, folder)
                    found = await asyncio.to_thread(
                        new_files,
                        folder,
                        known,
                        recursive=entry.recursive,
                        skip=skip,
                        settle=settle,
                        hotfolders=hotfolders,
                        raw=raw,
                    )
                    check = FolderCheck(folder, entry.recursive, found)
            except OSError as exc:
                log.warning("watched folder %s: %s", folder, exc)
                check = FolderCheck(folder, entry.recursive, error=str(exc))
            entry.checked_at = datetime.now(UTC)
            entry.found = len(check.new)
            entry.error = check.error
            checks.append(check)
        await session.commit()
    return checks
