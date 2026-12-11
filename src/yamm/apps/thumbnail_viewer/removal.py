"""Remove images from the catalog, or delete them (files into the trash folder).

* **remove**: only the catalog rows go (tags, prompt links with them); files stay. The
  JPEG of a RAW+JPEG pair counts as removed too, so the folder watch leaves it out.
  :func:`remove_folder` removes every image below a folder (sub-folders included) and
  stops watching the folder and the watched folders below it, e.g. before the folder
  moves somewhere the catalog should not follow.
* **delete**: the image file is moved into the trash together with its sidecars: the XMP
  sidecars (``a.jpg.xmp``, ``a.xmp``) and the prompt JSON (the linked prompt's file,
  ``a.json`` / ``a.info.json`` – names compared ignoring case –, in an export set also
  ``mdata/…/a.json``, and unlinked prompts whose key is the image name). A sidecar
  shared by name with another image that stays (``a.png`` next to ``a.jpg``) is kept,
  so is a prompt still linked to such an image.
  Every catalog row of the file (all Darktable versions) goes, with its embedding and
  the prompt rows of the moved JSON files. An image showing its upscaled file keeps its
  original file (with its sidecars and prompt JSON) unless ``with_originals`` is set.
  The JPEG of a RAW+JPEG pair goes with its RAW file, with its own sidecars.

Removed or deleted Darktable images are remembered in ``catalog_removed``, so a repeated
Darktable import does not bring them back. A folder import adds files found on disk
again, as Darktable does.
"""

import asyncio
import os
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from sqlalchemy import ColumnElement, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.catalog import in_folder
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogRemoved,
    CatalogRemovedFile,
    CatalogWatchFolder,
)
from yamm.apps.thumbnail_viewer.series import prune_series
from yamm.apps.thumbnail_viewer.undo import record_removal
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.export_sets import (
    IMAGE_DIR,
    META_DIR,
    image_dirs,
    image_set,
    meta_dirs,
    superseded,
)
from yamm.shared.files import is_media
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash

log = get_logger(__name__)

ACTION_REMOVE = "remove"
ACTION_DELETE = "delete"
#: sidecars named after the image stem (``a.xmp``) rather than the full name
STEM_SIDECARS = (".xmp", ".json", ".info.json")


@dataclass(slots=True)
class DeleteReport:
    """Outcome of deleting images."""

    #: catalog rows removed
    images: int = 0
    #: their ids (Darktable versions of a deleted file included)
    image_ids: list[int] = field(default_factory=list)
    #: source → target of every moved file (images and sidecars)
    moved: dict[str, str] = field(default_factory=dict)
    #: image path → error; these images stay in the catalog
    failed: dict[str, str] = field(default_factory=dict)
    prompts: int = 0


async def _remember(session: AsyncSession, images: Iterable[CatalogImage], action: str) -> None:
    rows = [
        {"darktable_id": i.darktable_id, "path": i.path, "action": action}
        for i in images
        if i.darktable_id is not None
    ]
    if rows:
        await session.execute(insert(CatalogRemoved).on_conflict_do_nothing(), rows)


def _companions(images: Iterable[CatalogImage]) -> list[str]:
    return [i.companion_path for i in images if i.companion_path]


@dataclass(frozen=True, slots=True)
class Removed:
    """Images removed from the catalog and the entry that takes it back."""

    image_ids: list[int]
    #: ``None``: nothing was removed
    undo_id: int | None


async def _remove_where(
    session: AsyncSession, condition: ColumnElement[bool], undo_group: str | None = None
) -> Removed:
    """Remove the images matching ``condition`` from the catalog (undoable, commits)."""
    images = list(await session.scalars(select(CatalogImage).where(condition)))
    undo_id = await record_removal(session, [i.id for i in images], undo_group)
    await _remember(session, images, ACTION_REMOVE)
    if images:  # the folder watch must not bring them back
        await session.execute(
            insert(CatalogRemovedFile).on_conflict_do_nothing(),
            [{"path": p} for p in {*(i.path for i in images), *_companions(images)}],
        )
    await session.execute(delete(CatalogImage).where(condition))
    await prune_series(session)
    await session.commit()
    log.info("removed %d images from the catalog", len(images))
    return Removed([i.id for i in images], undo_id)


async def remove_images(
    session: AsyncSession, image_ids: Sequence[int], undo_group: str | None = None
) -> Removed:
    """Remove the images from the catalog without touching files."""
    return await _remove_where(session, CatalogImage.id.in_(list(image_ids)), undo_group)


class FolderRemoveError(ValueError):
    """The folder cannot be removed from the catalog (relative path, the file system root)."""


@dataclass(frozen=True, slots=True)
class FolderRemoval:
    """What removing a folder from the catalog takes (or took) along."""

    folder: str
    #: ids of the catalog images below the folder (sub-folders included)
    image_ids: list[int]
    #: watched folders at or below the folder
    watches: int
    #: the entry that takes the removal back (not the watched folders)
    undo_id: int | None = None


def catalog_folder(raw: str) -> str:
    """Normalise a folder path as the catalog stores it; refuse relative paths and ``/``."""
    path = PurePosixPath(raw.strip())
    if not path.is_absolute() or ".." in path.parts:
        raise FolderRemoveError(f"no absolute folder path: {raw!r}")
    if path == PurePosixPath(path.anchor):
        raise FolderRemoveError("the file system root cannot be removed from the catalog")
    return str(path)


def _watched_below(folder: str) -> ColumnElement[bool]:
    column = CatalogWatchFolder.path
    return or_(column == folder, column.startswith(f"{folder}/", autoescape=True))


async def plan_folder_removal(session: AsyncSession, folder: str) -> FolderRemoval:
    """Return what :func:`remove_folder` would remove; nothing changes."""
    folder = catalog_folder(folder)
    ids = await session.scalars(
        select(CatalogImage.id).where(in_folder(folder, True)).order_by(CatalogImage.id)
    )
    watches = await session.scalar(
        select(func.count()).select_from(CatalogWatchFolder).where(_watched_below(folder))
    )
    return FolderRemoval(folder, list(ids), watches or 0)


async def remove_folder(
    session: AsyncSession, folder: str, undo_group: str | None = None
) -> FolderRemoval:
    """Remove every catalog image below ``folder`` and stop watching it; files stay.

    The removed files are remembered, so a watched parent folder does not bring them
    back; an explicit folder import adds them again.
    """
    folder = catalog_folder(folder)
    watches = await session.execute(
        delete(CatalogWatchFolder)
        .where(_watched_below(folder))
        .execution_options(synchronize_session=False)
    )
    removed = await _remove_where(session, in_folder(folder, True), undo_group)  # commits
    count = watches.rowcount  # type: ignore[attr-defined]
    ids = removed.image_ids
    log.info("removed folder %s from the catalog: %d images, %d watches", folder, len(ids), count)
    return FolderRemoval(folder, ids, count, removed.undo_id)


async def remove_missing(session: AsyncSession, undo_group: str | None = None) -> Removed:
    """Remove every image whose file is missing from the catalog."""
    return await _remove_where(session, CatalogImage.missing.is_(True), undo_group)


async def remove_variants(session: AsyncSession) -> int:
    """Remove PNG/WebP variants of export sets whose preferred file is catalogued too.

    Variants came into the catalog before the folder import skipped them; their files
    stay. Returns the number of images removed.
    """
    rows = await session.execute(
        select(CatalogImage.id, func.coalesce(CatalogImage.original_path, CatalogImage.path)).where(
            or_(
                CatalogImage.folder.endswith(f"/{IMAGE_DIR}"),
                CatalogImage.folder.contains(f"/{IMAGE_DIR}/."),
            )
        )
    )
    ids_by_path: dict[Path, list[int]] = defaultdict(list)
    for image_id, path in rows:
        ids_by_path[Path(path)].append(image_id)
    ids = [i for path in superseded(ids_by_path) for i in ids_by_path[path]]
    return len((await remove_images(session, ids)).image_ids) if ids else 0


type _Listing = dict[str, Path]


def _listing(folder: Path) -> _Listing:
    """Files directly in ``folder`` by lower-case name (empty if unreadable; blocking)."""
    try:
        with os.scandir(folder) as entries:
            return {e.name.casefold(): Path(e.path) for e in entries if e.is_file()}
    except OSError:
        return {}


def _shares_name(image: Path, others: Iterable[Path]) -> bool:
    key = image.stem.casefold()
    return any(o.stem.casefold() == key for o in others if o != image)


def sidecars_of(image: Path, staying: set[Path], listing: _Listing | None = None) -> list[Path]:
    """Existing XMP/JSON sidecars of ``image`` that no other (staying) image shares (blocking).

    ``staying`` are the image files of the folder that are not deleted; ``listing`` is
    the folder's listing (read if not given). Names are compared ignoring case.
    """
    files = _listing(image.parent) if listing is None else listing
    names = [f"{image.name}{suffix}" for suffix in (".xmp", ".json")]
    if not _shares_name(image, staying):
        names += [f"{image.stem}{suffix}" for suffix in STEM_SIDECARS]
    found = [files[n.casefold()] for n in names if n.casefold() in files]
    return list(dict.fromkeys(found))


def _alone(
    image: Path, staying: set[Path], deleted: set[Path], listing: Callable[[Path], _Listing]
) -> bool:
    """No other image of ``image``'s name stays in its folder or export set (blocking).

    In a set, the format variants (``img/.png/a.png``) count as staying images too.
    """
    if _shares_name(image, staying):
        return False
    if (set_dir := image_set(image)) is None:
        return True
    for folder in image_dirs(set_dir):
        others = (p for p in listing(folder).values() if is_media(p) and p not in deleted)
        if _shares_name(image, others):
            return False
    return True


def set_sidecars(image: Path, listing: Callable[[Path], _Listing] = _listing) -> list[Path]:
    """Prompt JSON named after ``image`` in the metadata folders of its export set (blocking)."""
    if (set_dir := image_set(image)) is None:
        return []
    names = {f"{image.stem}{suffix}".casefold() for suffix in (".json", ".info.json")}
    return [
        path
        for folder in meta_dirs(set_dir)
        for name, path in sorted(listing(folder).items())
        if name in names
    ]


def _staying_images(listing: _Listing, deleted: set[Path]) -> set[Path]:
    return {p for p in listing.values() if is_media(p) and p not in deleted}


async def _prompt_files(session: AsyncSession, row_ids: set[int]) -> dict[str, set[Path]]:
    """Prompt JSON files to move, by image path: only prompts linked to deleted rows only."""
    linked = (
        await session.execute(
            select(Prompt.id, Prompt.source_path, PromptImage.image_id, CatalogImage.path)
            .join(PromptImage, PromptImage.prompt_id == Prompt.id)
            .join(CatalogImage, CatalogImage.id == PromptImage.image_id)
            .where(
                Prompt.id.in_(
                    select(PromptImage.prompt_id).where(PromptImage.image_id.in_(row_ids))
                )
            )
        )
    ).all()
    images_of: dict[int, set[int]] = defaultdict(set)
    for prompt_id, _, image_id, _ in linked:
        images_of[prompt_id].add(image_id)
    files: dict[str, set[Path]] = defaultdict(set)
    for prompt_id, source, image_id, path in linked:
        if image_id in row_ids and images_of[prompt_id] <= row_ids:
            files[path].add(Path(source))
    return files


async def _unlinked_prompts(
    session: AsyncSession, images: Sequence[Path]
) -> dict[tuple[str, str], list[Path]]:
    """Unlinked prompts named after one of ``images``, by (folder, lower-case key).

    A second sidecar of the same name, or one whose image was imported after the last
    prompt import, has no link; it belongs to the image all the same.
    """
    if not images:
        return {}
    keys = {image.stem.casefold() for image in images}
    folders = {str(image.parent) for image in images}
    for image in images:
        if (set_dir := image_set(image)) is not None:
            folders |= {str(set_dir / IMAGE_DIR), str(set_dir / META_DIR)}
    rows = await session.execute(
        select(Prompt.folder, Prompt.key, Prompt.source_path).where(
            func.lower(Prompt.key).in_(keys),
            or_(
                *(Prompt.folder == f for f in folders),
                *(Prompt.folder.startswith(f"{f}/.", autoescape=True) for f in folders),
            ),
            ~exists().where(PromptImage.prompt_id == Prompt.id),
        )
    )
    found: dict[tuple[str, str], list[Path]] = defaultdict(list)
    for folder, key, source in rows:
        found[folder, key.casefold()].append(Path(source))
    return found


def _scope_folders(image: Path) -> list[str]:
    """Folders whose prompts may belong to ``image`` (its own, or its whole export set)."""
    if (set_dir := image_set(image)) is None:
        return [str(image.parent)]
    return [str(f) for f in [*image_dirs(set_dir), *meta_dirs(set_dir)]]


@dataclass(slots=True)
class DeletionPlan:
    """What deleting some images would do: the catalog rows and the files to move."""

    #: image paths (one per file, all Darktable versions included)
    paths: list[str] = field(default_factory=list)
    rows: list[CatalogImage] = field(default_factory=list)
    #: image path → files moved with it (the image first if it exists, then its sidecars)
    groups: dict[str, list[Path]] = field(default_factory=dict)
    #: image path → its original, for images showing their upscaled file
    originals: dict[str, Path] = field(default_factory=dict)
    #: number of those originals that exist (moved only ``with_originals``)
    existing_originals: int = 0
    #: image path → the JPEG of a RAW+JPEG pair (moved with it)
    companions: dict[str, Path] = field(default_factory=dict)

    @property
    def files(self) -> list[Path]:
        """Every file that would be moved."""
        return [f for group in self.groups.values() for f in group]


async def plan_deletion(
    session: AsyncSession, image_ids: Sequence[int], *, with_originals: bool = False
) -> DeletionPlan:
    """Find the catalog rows and files deleting ``image_ids`` would move (nothing changes).

    Originals of images showing their upscaled file stay (with their sidecars and the
    prompt JSON) unless ``with_originals``.
    """
    selected = await session.scalars(
        select(CatalogImage.path).where(CatalogImage.id.in_(list(image_ids)))
    )
    plan = DeletionPlan(paths=sorted(set(selected)))
    plan.rows = list(
        await session.scalars(select(CatalogImage).where(CatalogImage.path.in_(plan.paths)))
    )
    prompt_files = await _prompt_files(session, {r.id for r in plan.rows})
    unlinked = await _unlinked_prompts(session, [Path(p) for p in plan.paths])
    plan.originals = {r.path: Path(r.original_path) for r in plan.rows if r.original_path}
    plan.companions = {r.path: Path(r.companion_path) for r in plan.rows if r.companion_path}

    # the JPEG of a pair goes too: it does not keep the sidecars named after both
    deleted = {Path(p) for p in plan.paths} | set(plan.companions.values())
    if with_originals:
        deleted |= set(plan.originals.values())
    by_folder: dict[Path, set[Path]] = defaultdict(set)
    for path in plan.paths:  # originals join the group of their upscaled image
        by_folder[Path(path).parent].add(Path(path))

    listings: dict[Path, _Listing] = {}

    def cached(folder: Path) -> _Listing:
        if folder not in listings:
            listings[folder] = _listing(folder)
        return listings[folder]

    def collect() -> None:
        for folder, images in sorted(by_folder.items()):
            listing = cached(folder)
            staying = _staying_images(listing, deleted)
            for image in sorted(images):
                group = [image] if image.is_file() else []  # a missing file: sidecars only
                group += sidecars_of(image, staying, listing)
                if (companion := plan.companions.get(str(image))) is not None:
                    group += [companion] if companion.is_file() else []
                    group += sidecars_of(companion, staying, cached(companion.parent))
                own = set(prompt_files.get(str(image), ()))
                if _alone(image, staying, deleted, cached):
                    own |= set(set_sidecars(image, cached))
                    for scope in _scope_folders(image):
                        own |= set(unlinked.get((scope, image.stem.casefold()), ()))
                prompts = [f for f in sorted(own) if f.is_file()]
                original = plan.originals.get(str(image))
                if original is not None and original.is_file():
                    plan.existing_originals += 1
                if original is None:
                    group += prompts
                elif with_originals:
                    group += [original] if original.is_file() else []
                    group += sidecars_of(original, staying) + prompts
                # else: the original stays a plain file, with its sidecars and prompt
                plan.groups[str(image)] = list(dict.fromkeys(group))

    await asyncio.to_thread(collect)
    return plan


async def delete_images(
    session: AsyncSession,
    image_ids: Sequence[int],
    trash_dir: Path,
    *,
    with_originals: bool = False,
) -> DeleteReport:
    """Move the image files with their sidecars into ``trash_dir`` and drop them.

    ``with_originals`` also moves the originals of images showing their upscaled file.
    """
    report = DeleteReport()
    plan = await plan_deletion(session, image_ids, with_originals=with_originals)
    paths, rows = plan.paths, plan.rows

    def move_all() -> None:
        for image, group in plan.groups.items():
            try:
                moved = move_group_to_trash(group, trash_dir)
            except OSError as exc:
                report.failed[image] = str(exc)
                log.warning("cannot delete %s: %s", image, exc)
                continue
            report.moved |= {str(s): str(t) for s, t in moved.items()}

    await asyncio.to_thread(move_all)
    done = [p for p in paths if p not in report.failed]
    gone = [r for r in rows if r.path in done]
    await _remember(session, gone, ACTION_DELETE)
    await session.execute(delete(CatalogImage).where(CatalogImage.id.in_([r.id for r in gone])))
    await prune_series(session)
    originals = [str(o) for p, o in plan.originals.items() if p in done]
    moved_originals = [o for o in originals if o in report.moved]
    companions = [str(c) for p, c in plan.companions.items() if p in done]
    await session.execute(
        delete(ImageEmbedding).where(
            ImageEmbedding.file_path.in_(done + moved_originals + companions)
        )
    )
    await session.execute(delete(UpscaleResult).where(UpscaleResult.output_path.in_(done)))
    removed_prompts = await session.execute(
        delete(Prompt).where(Prompt.source_path.in_(list(report.moved))).returning(Prompt.id)
    )
    report.prompts = len(removed_prompts.all())
    report.images = len(gone)
    report.image_ids = [r.id for r in gone]
    await session.commit()
    log.info(
        "deleted %d images (%d files moved to %s, %d failed)",
        report.images,
        len(report.moved),
        trash_dir,
        len(report.failed),
    )
    return report
