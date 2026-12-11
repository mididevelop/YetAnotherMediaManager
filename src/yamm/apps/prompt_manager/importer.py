"""Read prompt sidecars next to the images and link them to the catalog.

A folder is handled as a unit: its ``*.json`` files are parsed (unchanged files, by
content hash, are skipped), stored in ``prompts`` and then every catalog image of the
folder is linked to the prompt whose key is the image name without extension
(``meta.id`` / ``filename`` first, the sidecar's own file name second). In an export set
of Tornado or AIMG+ (``<set>/img/…`` and ``<set>/mdata/.json``, see
:mod:`yamm.shared.export_sets`) the prompts belong to the images of the whole set. A linked image
without a capture date of its own (none, or only the file's modification time) takes
the prompt's creation date. The files are only read; repeated imports are cheap and
favorites are kept.
"""

import asyncio
import hashlib
import os
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Integer,
    SQLColumnExpression,
    column,
    delete,
    func,
    or_,
    select,
    update,
    values,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.prompt_manager.parser import (
    NotAPromptError,
    PromptData,
    PromptParseError,
    is_prompt_sidecar,
    load_prompt_file,
    sidecar_key,
)
from yamm.apps.prompt_manager.queries import UnlinkedPrompt
from yamm.apps.thumbnail_viewer.models import TAKEN_PROMPT, TAKEN_REPLACEABLE, CatalogImage
from yamm.shared.database import affected_rows, table_of
from yamm.shared.export_sets import IMAGE_DIR, META_DIR, export_set, image_dirs, set_dirs
from yamm.shared.files import is_media
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger

log = get_logger(__name__)

MAX_ERRORS = 50


@dataclass(slots=True)
class PromptImportProgress:
    """Live counters of a prompt import."""

    folders: int = 0
    folders_done: int = 0
    files: int = 0
    #: JSON files that are no prompt sidecars
    ignored: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    failed: int = 0
    #: catalog images of the handled folders that have a prompt afterwards
    linked: int = 0
    #: prompts of the handled folders without a catalog image
    unmatched: int = 0
    #: images whose date was set from their prompt's creation date
    dated: int = 0
    seconds: float = 0.0
    current: str | None = None
    errors: list[str] = field(default_factory=list)

    def error(self, message: str) -> None:
        """Count a failed file, log it and keep the first messages."""
        log.warning("prompt import: %s", message)
        self.failed += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(message)


@dataclass(frozen=True, slots=True)
class SidecarFile:
    """One sidecar read from disk."""

    path: Path
    content_hash: str
    data: PromptData | None = None
    raw: dict[str, Any] | None = None
    error: str | None = None
    ignored: bool = False


def read_sidecar_file(path: Path) -> SidecarFile:
    """Read, hash and parse one sidecar (blocking)."""
    try:
        content = path.read_bytes()
    except OSError as exc:
        return SidecarFile(path, "", error=f"{path}: {exc}")
    digest = hashlib.sha1(content).hexdigest()
    try:
        data, raw = load_prompt_file(path)
    except NotAPromptError:
        return SidecarFile(path, digest, ignored=True)
    except (OSError, PromptParseError) as exc:
        return SidecarFile(path, digest, error=f"{path}: {exc}")
    return SidecarFile(path, digest, data, raw)


def sidecars_in(folder: Path) -> list[Path]:
    """Return the candidate sidecar files directly in ``folder`` (blocking)."""
    try:
        return sorted(p for p in folder.iterdir() if is_prompt_sidecar(p) and p.is_file())
    except OSError:
        return []


def folders_below(root: Path, *, recursive: bool) -> list[Path]:
    """``root`` and, with ``recursive``, all its sub-folders (blocking)."""
    if not recursive:
        return [root]
    found = [Path(d) for d, _, _ in os.walk(root)]
    return sorted(found)


def with_set_folders(folders: Iterable[Path]) -> list[Path]:
    """``folders`` plus all folders of the export sets they belong to (blocking)."""
    found = dict.fromkeys(folders)
    for folder in list(found):
        if (set_dir := export_set(folder)) is not None:
            found |= dict.fromkeys(set_dirs(set_dir))
    return sorted(found)


def _row(sidecar: SidecarFile) -> dict[str, Any]:
    data = sidecar.data
    assert data is not None
    return {
        "source_path": str(sidecar.path),
        "folder": str(sidecar.path.parent),
        "key": data.key or sidecar_key(sidecar.path),
        "format": data.format,
        "content_hash": sidecar.content_hash,
        "core": data.core,
        "starter": data.starter,
        "ending": data.ending,
        "negative": data.negative,
        "effective": data.effective,
        "effective_hash": data.effective_hash,
        "model": data.model,
        "sampler": data.sampler,
        "seed": data.seed,
        "steps": data.steps,
        "cfg_scale": data.cfg_scale,
        "width": data.width,
        "height": data.height,
        "generated_at": data.generated_at,
        "raw": sidecar.raw,
    }


async def store_sidecars(
    session: AsyncSession, folder: Path, sidecars: Sequence[SidecarFile]
) -> tuple[int, int, int]:
    """Insert new and update changed prompts of ``folder``; return (new, updated, same)."""
    known = dict(
        (
            await session.execute(
                select(Prompt.source_path, Prompt.content_hash).where(Prompt.folder == str(folder))
            )
        ).all()
    )
    new: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for sidecar in sidecars:
        if sidecar.data is None:
            continue
        old_hash = known.get(str(sidecar.path))
        if old_hash is None:
            new.append(_row(sidecar))
        elif old_hash != sidecar.content_hash:
            changed.append(_row(sidecar))
    if new:
        await session.execute(insert(Prompt).on_conflict_do_nothing(), new)
    for row in changed:
        await session.execute(
            update(Prompt).where(Prompt.source_path == row["source_path"]).values(**row)
        )
    unchanged = sum(s.data is not None for s in sidecars) - len(new) - len(changed)
    return len(new), len(changed), unchanged


def _stem(filename: str) -> str:
    return Path(filename).stem.casefold()


class UnlinkedReason(StrEnum):
    """Why a prompt has no catalog image."""

    #: an image of that name lies next to the sidecar but is not in the catalog
    NOT_IN_CATALOG = "not_in_catalog"
    #: no image of that name in the folder (deleted, moved or renamed)
    NO_IMAGE = "no_image"
    #: the folder cannot be read (not mounted, drive missing)
    FOLDER_MISSING = "folder_missing"


def explain_unlinked(
    prompts: Sequence[UnlinkedPrompt],
) -> list[tuple[UnlinkedReason, str | None]]:
    """Return why each prompt has no image and the file name found, if any (blocking)."""
    listings: dict[str, dict[str, str] | None] = {}
    result: list[tuple[UnlinkedReason, str | None]] = []
    for prompt in prompts:
        if prompt.folder not in listings:
            listings[prompt.folder] = _image_names(Path(prompt.folder))
        images = listings[prompt.folder]
        if images is None:
            result.append((UnlinkedReason.FOLDER_MISSING, None))
            continue
        name = images.get(prompt.key.casefold()) or images.get(
            sidecar_key(Path(prompt.source_path)).casefold()
        )
        result.append(
            (UnlinkedReason.NOT_IN_CATALOG, name) if name else (UnlinkedReason.NO_IMAGE, None)
        )
    return result


def _image_names(folder: Path) -> dict[str, str] | None:
    """Image file names next to a sidecar (in its whole export set) by name (blocking)."""
    set_dir = export_set(folder)
    folders = image_dirs(set_dir) if set_dir is not None else [folder]
    names: dict[str, str] = {}
    readable = False
    for path in folders:
        try:
            with os.scandir(path) as entries:
                for e in entries:
                    if is_media(Path(e.name)):
                        names.setdefault(_stem(e.name), e.name)
            readable = True
        except OSError:
            continue
    return names if readable else None


def _in_tree(folder: SQLColumnExpression[str], base: Path) -> ColumnElement[bool]:
    """``folder`` is ``base`` or one of its hidden sub-folders."""
    return or_(folder == str(base), folder.startswith(f"{base}/.", autoescape=True))


def link_scope(folder: Path) -> Path:
    """Return the folder that links ``folder``'s images and prompts (one per export set)."""
    set_dir = export_set(folder)
    return folder if set_dir is None else set_dir / IMAGE_DIR


async def link_folder(session: AsyncSession, folder: Path) -> tuple[int, int, int]:
    """Link the catalog images of ``folder`` (its whole export set) to the prompts.

    Keys from the file content win over keys derived from the sidecar's file name; an
    image gets at most one prompt (the oldest matching one). Returns (linked images,
    prompts without image, images dated from their prompt).
    """
    set_dir = export_set(folder)
    if set_dir is None:
        image_where = CatalogImage.folder == str(folder)
        prompt_where = Prompt.folder == str(folder)
    else:
        image_where = _in_tree(CatalogImage.folder, set_dir / IMAGE_DIR)
        prompt_where = or_(
            _in_tree(Prompt.folder, set_dir / META_DIR),
            _in_tree(Prompt.folder, set_dir / IMAGE_DIR),
        )
    # an image switched to its upscaled file keeps the prompt of its original's name
    images = (
        await session.execute(
            select(
                CatalogImage.id,
                func.coalesce(CatalogImage.original_path, CatalogImage.filename),
            ).where(image_where)
        )
    ).all()
    prompts = (
        await session.execute(
            select(Prompt.id, Prompt.key, Prompt.source_path, Prompt.generated_at)
            .where(prompt_where)
            .order_by(Prompt.id)
        )
    ).all()
    by_stem: dict[str, list[int]] = defaultdict(list)
    for image_id, filename in images:
        by_stem[_stem(filename)].append(image_id)

    links: dict[int, int] = {}
    used: set[int] = set()
    for keys in (
        [(pid, key.casefold()) for pid, key, _, _ in prompts],
        [(pid, sidecar_key(Path(path)).casefold()) for pid, _, path, _ in prompts],
    ):
        for prompt_id, key in keys:
            for image_id in by_stem.get(key, []):
                if image_id not in links:
                    links[image_id] = prompt_id
                    used.add(prompt_id)

    image_ids = [image_id for image_id, _ in images]
    if image_ids:
        await session.execute(delete(PromptImage).where(PromptImage.image_id.in_(image_ids)))
    if links:
        await session.execute(
            insert(PromptImage),
            [{"image_id": i, "prompt_id": p} for i, p in links.items()],
        )
    created = {pid: date for pid, _, _, date in prompts if date is not None}
    dated = await _date_from_prompts(
        session, {i: created[p] for i, p in links.items() if p in created}
    )
    return len(links), len(prompts) - len(used), dated


async def _date_from_prompts(session: AsyncSession, dates: dict[int, datetime]) -> int:
    """Set ``taken_at`` of images without a better date to their prompt's creation date.

    Catalog dates are local times without zone, like EXIF dates; the prompt dates (UTC)
    are converted to the local zone.
    """
    if not dates:
        return 0
    table = table_of(CatalogImage)
    rows = [(i, d.astimezone().replace(tzinfo=None)) for i, d in dates.items()]
    changed = 0
    for start in range(0, len(rows), 5000):
        data = values(
            column("image_id", Integer), column("taken", DateTime), name="prompt_dates"
        ).data(rows[start : start + 5000])
        result = await session.execute(
            update(table)
            .where(
                table.c.id == data.c.image_id,
                or_(
                    table.c.taken_source.is_(None),
                    *(table.c.taken_source == s for s in (*TAKEN_REPLACEABLE, TAKEN_PROMPT)),
                ),
                table.c.taken_at.is_distinct_from(data.c.taken),
            )
            .values(taken_at=data.c.taken, taken_source=TAKEN_PROMPT)
        )
        changed += affected_rows(result)
    return changed


async def catalog_folders(session: AsyncSession) -> list[Path]:
    """All folders that contain catalog images."""
    rows = await session.scalars(select(CatalogImage.folder).distinct().order_by("folder"))
    return [Path(f) for f in rows]


async def import_prompts(
    session_factory: async_sessionmaker[AsyncSession],
    roots: Iterable[Path] | None = None,
    *,
    recursive: bool = False,
    workers: int = 4,
    progress: PromptImportProgress | None = None,
    cancel: CancelToken | None = None,
) -> PromptImportProgress:
    """Read the sidecars of ``roots`` (default: every catalog folder) and link them.

    Each folder is committed on its own, so an interrupted import keeps what it did. The
    images are linked after all sidecars are read (an export set keeps them apart).
    ``cancel`` stops it between folders; folders read but not linked yet are linked by
    the next import.
    """
    progress = progress or PromptImportProgress()
    start = time.perf_counter()
    if roots is None:
        async with session_factory() as session:
            folders = await catalog_folders(session)
    else:
        folders = []
        for root in roots:
            folders += await asyncio.to_thread(folders_below, root, recursive=recursive)
    folders = await asyncio.to_thread(with_set_folders, folders)
    progress.folders = len(folders)
    scopes: dict[Path, None] = {}

    with ThreadPoolExecutor(workers, "yamm-prompt-import") as pool:
        for folder in folders:
            if cancel is not None:
                cancel.check()
            progress.current = str(folder)
            files = await asyncio.to_thread(sidecars_in, folder)
            sidecars = await asyncio.to_thread(lambda f=files: list(pool.map(read_sidecar_file, f)))
            async with session_factory() as session:
                if sidecars:
                    new, updated, same = await store_sidecars(session, folder, sidecars)
                    progress.new += new
                    progress.updated += updated
                    progress.unchanged += same
                    await session.commit()
            scopes[link_scope(folder)] = None
            progress.files += len(sidecars)
            for sidecar in sidecars:
                if sidecar.error:
                    progress.error(sidecar.error)
                progress.ignored += sidecar.ignored
            progress.folders_done += 1
            progress.seconds = round(time.perf_counter() - start, 1)
    for folder in scopes:
        if cancel is not None:
            cancel.check()
        progress.current = str(folder)
        async with session_factory() as session:
            linked, unmatched, dated = await link_folder(session, folder)
            await session.commit()
        progress.linked += linked
        progress.unmatched += unmatched
        progress.dated += dated
        progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    log.info("prompt import done: %s", progress)
    return progress
