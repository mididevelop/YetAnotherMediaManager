"""Delete a whole folder with everything in it (files into the trash folder).

The catalog images below the folder are deleted the usual way first
(:func:`~.removal.delete_images`, in chunks): each image goes into the trash with its XMP
sidecars, its prompt JSON (also one in a sibling metadata folder of an export set) and an
upscaled image's original; deleted Darktable images are remembered. Then everything left
in the folder – files that are not in the catalog, sidecars of nothing, empty
sub-folders – follows into the same trash folder (``trash/<date>/<absolute path>``, a
second deletion of the day with the same paths goes to ``<date>_2`` …) and the empty
folders are removed.

Finally the catalog forgets what still pointed below the folder: prompts, CNN
embeddings, upscale results, entries of removed files, watched folders and the folders
the folder view hides. Only the catalog in use follows; images another catalog keeps in
this folder are then missing there.
"""

import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import ColumnElement, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer.catalog import in_folder
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogRemovedFile,
    CatalogWatchFolder,
)
from yamm.apps.thumbnail_viewer.removal import delete_images
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.catalogs import CatalogInfo, normalise_hidden_dirs
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash

log = get_logger(__name__)

#: catalog images deleted per transaction
CHUNK = 500


class FolderDeleteError(ValueError):
    """The folder cannot be deleted (missing, a media root, the trash folder, ...)."""


@dataclass(slots=True)
class FolderContents:
    """What a folder holds: its catalog images and everything on disk."""

    #: catalog images below the folder (its sub-folders included)
    images: int = 0
    #: files on disk below the folder (any kind, catalog images included)
    files: int = 0
    #: sub-folders at any depth
    folders: int = 0
    #: bytes of those files
    size: int = 0


@dataclass(slots=True)
class FolderDeleteProgress:
    """Progress and outcome of deleting a folder."""

    #: catalog images to delete, then deleted so far
    total: int = 0
    done: int = 0
    images: int = 0
    #: files moved into the trash (images, sidecars and everything else)
    files: int = 0
    prompts: int = 0
    #: image path → error; these images stay in the catalog, the folder stays
    failed: dict[str, str] = field(default_factory=dict)
    #: where the rest of the folder went
    trash: str | None = None


def _under(column: InstrumentedAttribute[str], folder: str) -> ColumnElement[bool]:
    return or_(column == folder, column.startswith(f"{folder}/", autoescape=True))


def scan_folder(folder: Path) -> FolderContents:
    """Count the files, sub-folders and bytes below ``folder`` (blocking)."""
    contents = FolderContents()
    for current, dirs, files in os.walk(folder):
        contents.folders += len(dirs)
        contents.files += len(files)
        for name in files:
            try:
                contents.size += os.lstat(os.path.join(current, name)).st_size
            except OSError:
                continue
    return contents


async def folder_contents(session: AsyncSession, folder: Path) -> FolderContents:
    """Return what deleting ``folder`` would take along (nothing changes)."""
    contents = await asyncio.to_thread(scan_folder, folder)
    contents.images = (
        await session.scalar(
            select(func.count()).select_from(CatalogImage).where(in_folder(str(folder), True))
        )
        or 0
    )
    return contents


def _rest_to_trash(folder: Path, trash_dir: Path) -> tuple[int, str | None]:
    """Move what is left below ``folder`` into the trash and remove the folders (blocking).

    Files and symbolic links (also links to folders, which are not followed) move; the
    folders are removed once empty, the deepest first. Returns the number of entries
    moved and the trash folder they went to.
    """
    entries: list[Path] = []
    folders: list[Path] = []
    for current, dirs, names in os.walk(folder):
        folders.append(Path(current))
        entries += [Path(current, name) for name in names]
        entries += [Path(current, name) for name in dirs if os.path.islink(Path(current, name))]
    moved = move_group_to_trash(sorted(entries), trash_dir) if entries else {}
    for empty in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        empty.rmdir()  # a file that arrived meanwhile stops the deletion here
    if not moved:
        return 0, None
    source, target = next(iter(moved.items()))
    base = target
    for _ in source.absolute().relative_to(source.absolute().anchor).parts:
        base = base.parent
    return len(moved), str(base)


async def _forget(session: AsyncSession, folder: str) -> int:
    """Drop the catalog rows that still point below ``folder``; return the prompts dropped."""
    prompts = await session.execute(
        delete(Prompt)
        .where(or_(_under(Prompt.source_path, folder), _under(Prompt.folder, folder)))
        .returning(Prompt.id)
    )
    for model, column in (
        (ImageEmbedding, ImageEmbedding.file_path),
        (UpscaleResult, UpscaleResult.output_path),
        (CatalogRemovedFile, CatalogRemovedFile.path),
        (CatalogWatchFolder, CatalogWatchFolder.path),
    ):
        await session.execute(
            delete(model).where(_under(column, folder)).execution_options(synchronize_session=False)
        )
    migrated = await session.scalar(
        text(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = 'catalog_info' AND column_name = 'hidden_dirs'"
        )
    )
    if migrated:
        hidden = list(await session.scalar(select(CatalogInfo.hidden_dirs)) or [])
        kept = [p for p in hidden if p != folder and not p.startswith(f"{folder}/")]
        if kept != hidden:
            await session.execute(
                update(CatalogInfo)
                .values(hidden_dirs=normalise_hidden_dirs(kept))
                .execution_options(synchronize_session=False)
            )
    return len(prompts.all())


async def delete_folder(
    factory: async_sessionmaker[AsyncSession],
    folder: Path,
    trash_dir: Path,
    *,
    progress: FolderDeleteProgress | None = None,
    on_images: Callable[[list[int]], object] | None = None,
) -> FolderDeleteProgress:
    """Move ``folder`` with everything in it into ``trash_dir`` (see the module docstring).

    ``on_images`` gets the ids of each chunk of deleted catalog images (thumbnails). If
    an image cannot be moved, it stays in the catalog and the folder stays with what is
    left in it.
    """
    progress = progress or FolderDeleteProgress()
    path = str(folder)
    async with factory() as session:
        ids = list(
            await session.scalars(
                select(CatalogImage.id).where(in_folder(path, True)).order_by(CatalogImage.id)
            )
        )
    progress.total = len(ids)
    for start in range(0, len(ids), CHUNK):
        async with factory() as session:
            report = await delete_images(
                session, ids[start : start + CHUNK], trash_dir, with_originals=True
            )
        progress.done = min(start + CHUNK, len(ids))
        progress.images += report.images
        progress.files += len(report.moved)
        progress.prompts += report.prompts
        progress.failed |= report.failed
        if on_images is not None and report.image_ids:
            result = on_images(report.image_ids)
            if asyncio.iscoroutine(result):
                await result
    if progress.failed:
        raise FolderDeleteError(
            f"{len(progress.failed)} image(s) could not be moved into the trash; "
            f"{folder} stays (e.g. {next(iter(progress.failed.items()))})"
        )
    if await asyncio.to_thread(folder.exists):
        moved, where = await asyncio.to_thread(_rest_to_trash, folder, trash_dir)
        progress.files += moved
        progress.trash = where
    async with factory() as session:
        progress.prompts += await _forget(session, path)
        await session.commit()
    log.info(
        "deleted folder %s: %d images, %d files moved to %s",
        folder,
        progress.images,
        progress.files,
        trash_dir,
    )
    return progress
