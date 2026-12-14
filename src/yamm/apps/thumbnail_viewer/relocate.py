"""Move the paths of a folder in the catalog (``yamm-relocate OLD NEW``).

The catalog stores absolute paths. When images move to another folder or drive, or the
catalog moves to a computer that mounts them elsewhere, the paths are rewritten here,
keeping every rating, tag and edit: catalog images (incl. upscaled originals and the
JPEGs of RAW+JPEG pairs), the
lists of removed images, prompts, CNN embeddings, upscale results, watched folders, the
folder of saved collections, the folders the folder view hides (``hidden_dirs``) and the
variant folders of the duplicate scan (``variant_dirs``).
``--move`` moves the folders (or image files) on disk first, see :mod:`.moving`. Files
are never touched and the thumbnails stay valid (they belong to the image id).

``OLD`` matches whole path components (``/a/b`` moves ``/a/b/c.jpg``, not
``/a/bc.jpg``). Where the new path is already taken, the rows of the old path give way
for prompts, embeddings and upscale results (they describe the same file); catalog
images are never merged: the move is refused. Afterwards the ``missing`` flag of the
moved images says whether their file is found at the new place; if none is found the
move is refused unless forced (a typo would otherwise mark everything missing).

The server must be stopped (the instance lock is taken) and a safety backup comes first;
``--dry-run`` only shows what would move and also works next to a running server.
"""

import asyncio
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import (
    ColumnElement,
    String,
    case,
    column,
    delete,
    func,
    or_,
    select,
    update,
    values,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, aliased

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.name_tagger.models import CatalogNameRule
from yamm.apps.prompt_manager.importer import link_folder
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer.models import (
    CatalogCollection,
    CatalogImage,
    CatalogRemoved,
    CatalogRemovedFile,
    CatalogWatchFolder,
)
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.catalogs import change_dir_lists
from yamm.shared.database import affected_rows
from yamm.shared.logging import get_logger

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
    return affected_rows(result)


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
    return affected_rows(result)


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


async def move_collections(session: AsyncSession, old: str, new: str) -> int:
    """Move the folder and paths of saved collections; return the collections changed."""
    changed = 0
    for collection in await session.scalars(select(CatalogCollection)):
        if (moved := _move_filter(collection.filter, old, new)) is not None:
            collection.filter = moved
            changed += 1
    await session.flush()
    return changed


async def move_dir_lists(session: AsyncSession, old: str, new: str) -> int:
    """Move the catalog's hidden and variant folders below ``old``; return how many moved."""
    return await change_dir_lists(session, lambda p: moved_path(p, old, new) or p)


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
            CatalogImage.companion_path,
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

    replaced += await _drop_clashes(session, CatalogRemovedFile, CatalogRemovedFile.path, old, new)
    removed += await _move(session, CatalogRemovedFile, [CatalogRemovedFile.path], old, new)
    replaced += await _drop_clashes(session, CatalogWatchFolder, CatalogWatchFolder.path, old, new)
    await _move(session, CatalogWatchFolder, [CatalogWatchFolder.path], old, new)
    await _drop_clashes(session, CatalogNameRule, CatalogNameRule.dir, old, new)
    await _move(session, CatalogNameRule, [CatalogNameRule.dir], old, new)
    collections = await move_collections(session, old, new)
    if listed := await move_dir_lists(session, old, new):
        log.info("relocate: %d hidden or variant folders moved", listed)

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


async def relocate_file(
    session: AsyncSession, old: str, new: str, sidecars: Sequence[tuple[str, str]] = ()
) -> RelocateReport:
    """Move the stored paths of one image file and of its moved ``sidecars``.

    Like :func:`relocate` for a single file (the caller commits): the image keeps its
    data, takes the new folder and is missing unless its file is at the new place. The
    sidecars are ``(old, new)`` paths of its XMP and prompt files. Raises
    :class:`RelocateError` if another catalog image has the new path.
    """
    old, new = normalise(old), normalise(new)
    if await session.scalar(select(func.count()).where(CatalogImage.path == new)):
        raise RelocateError(f"{new} is a catalog image already")
    images = await _move(
        session,
        CatalogImage,
        [
            CatalogImage.path,
            CatalogImage.source_path,
            CatalogImage.original_path,
            CatalogImage.companion_path,
        ],
        old,
        new,
    )
    found = await asyncio.to_thread(os.path.isfile, new)
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.path == new)
        .values(folder=str(PurePosixPath(new).parent), missing=not found)
        .execution_options(synchronize_session=False)
    )
    removed = await _move(session, CatalogRemoved, [CatalogRemoved.path], old, new)
    replaced = await _drop_clashes(session, CatalogRemovedFile, CatalogRemovedFile.path, old, new)
    removed += await _move(session, CatalogRemovedFile, [CatalogRemovedFile.path], old, new)

    prompts = 0
    for sidecar_old, sidecar_new in sidecars:
        sidecar_old, sidecar_new = normalise(sidecar_old), normalise(sidecar_new)
        replaced += await _drop_clashes(
            session, Prompt, Prompt.source_path, sidecar_old, sidecar_new
        )
        prompts += await _move(session, Prompt, [Prompt.source_path], sidecar_old, sidecar_new)
        await session.execute(
            update(Prompt)
            .where(Prompt.source_path == sidecar_new)
            .values(folder=str(PurePosixPath(sidecar_new).parent))
            .execution_options(synchronize_session=False)
        )
    if prompts:  # link the image to its prompt in the new folder
        await link_folder(session, Path(new).parent)

    replaced += await _drop_clashes(session, ImageEmbedding, ImageEmbedding.file_path, old, new)
    embeddings = await _move(session, ImageEmbedding, [ImageEmbedding.file_path], old, new)
    replaced += await _drop_clashes(session, UpscaleResult, UpscaleResult.output_path, old, new)
    upscales = await _move(
        session, UpscaleResult, [UpscaleResult.source_path, UpscaleResult.output_path], old, new
    )
    collections = await move_collections(session, old, new)
    report = RelocateReport(
        old=old,
        new=new,
        images=images,
        found=int(found and images > 0),
        removed=removed,
        prompts=prompts,
        embeddings=embeddings,
        upscales=upscales,
        collections=collections,
        replaced=replaced,
    )
    log.info("relocate file: %s", report)
    return report


@dataclass(frozen=True, slots=True)
class FilesReport:
    """Rows whose paths :func:`relocate_files` moved."""

    images: int
    prompts: int


def _pairs(pairs: Sequence[tuple[str, str]]) -> Any:
    """``(old, new, new folder)`` rows as a ``VALUES`` list named ``m``."""
    rows = [(old, new, str(PurePosixPath(new).parent)) for old, new in pairs]
    return values(
        column("old", String), column("new", String), column("folder", String), name="m"
    ).data(rows)


def _model(key: InstrumentedAttribute[Any]) -> type[Any]:
    """Return the mapped class ``key`` belongs to."""
    model = key.class_
    assert isinstance(model, type)  # a class attribute, never one of an alias
    return model


async def _move_exact(
    session: AsyncSession, key: InstrumentedAttribute[Any], pairs: Any, **extra: Any
) -> int:
    """Set ``key`` from ``m.old`` to ``m.new`` (plus ``extra`` columns); rows changed."""
    result = await session.execute(
        update(_model(key))
        .where(key == pairs.c.old)
        .values({key.key: pairs.c.new, **extra})
        .execution_options(synchronize_session=False)
    )
    return affected_rows(result)


async def _drop_exact(session: AsyncSession, key: InstrumentedAttribute[Any], pairs: Any) -> None:
    """Delete rows at ``m.old`` whose ``m.new`` is taken already (unique ``key``)."""
    model = _model(key)
    other = aliased(model)
    taken = select(getattr(other, key.key)).where(getattr(other, key.key) == pairs.c.new)
    await session.execute(
        delete(model)
        .where(key == pairs.c.old, taken.exists())
        .execution_options(synchronize_session=False)
    )


async def relocate_files(
    session: AsyncSession,
    files: Sequence[tuple[str, str]],
    sidecars: Sequence[tuple[str, str]] = (),
) -> FilesReport:
    """Move the stored paths of many moved image files and sidecars at once.

    Like :func:`relocate_file` for exact file paths (the caller commits), but set based:
    one statement per table for all ``(old, new)`` pairs, so splitting folders with
    thousands of images stays fast. The files are expected at the new place (``missing``
    is cleared); prompt links stay (they belong to the ids). Raises
    :class:`RelocateError` if another catalog image has one of the new paths.
    """
    if not files and not sidecars:
        return FilesReport(0, 0)
    olds = [old for old, _ in files]
    news = [new for _, new in files]
    clash = await session.scalar(
        select(CatalogImage.path).where(CatalogImage.path.in_(news), CatalogImage.path.not_in(olds))
    )
    if clash is not None:
        raise RelocateError(f"{clash} is a catalog image already")
    images = 0
    if files:
        m = _pairs(files)
        images = await _move_exact(session, CatalogImage.path, m, folder=m.c.folder, missing=False)
        await _move_exact(session, CatalogImage.source_path, _pairs(files))
        await _move_exact(session, CatalogImage.original_path, _pairs(files))
        await _move_exact(session, CatalogImage.companion_path, _pairs(files))
        await _move_exact(session, CatalogRemoved.path, _pairs(files))
        await _drop_exact(session, CatalogRemovedFile.path, _pairs(files))
        await _move_exact(session, CatalogRemovedFile.path, _pairs(files))
        await _drop_exact(session, ImageEmbedding.file_path, _pairs(files))
        await _move_exact(session, ImageEmbedding.file_path, _pairs(files))
        await _drop_exact(session, UpscaleResult.output_path, _pairs(files))
        await _move_exact(session, UpscaleResult.output_path, _pairs(files))
        await _move_exact(session, UpscaleResult.source_path, _pairs(files))
    prompts = 0
    if sidecars:
        await _drop_exact(session, Prompt.source_path, _pairs(sidecars))
        m = _pairs(sidecars)
        prompts = await _move_exact(session, Prompt.source_path, m, folder=m.c.folder)
    return FilesReport(images, prompts)
