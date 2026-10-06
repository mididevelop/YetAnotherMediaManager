"""Read prompt sidecars next to the images and link them to the catalog.

A folder is handled as a unit: its ``*.json`` files are parsed (unchanged files, by
content hash, are skipped), stored in ``prompts`` and then every catalog image of the
folder is linked to the prompt whose key is the image name without extension
(``meta.id`` / ``filename`` first, the sidecar's own file name second). The files are
only read; repeated imports are cheap and favorites are kept.
"""

import asyncio
import hashlib
import os
import time
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update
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
from yamm.apps.thumbnail_viewer.models import CatalogImage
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
    seconds: float = 0.0
    current: str | None = None
    errors: list[str] = field(default_factory=list)

    def error(self, message: str) -> None:
        """Count a failed file and keep the first messages."""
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


async def link_folder(session: AsyncSession, folder: Path) -> tuple[int, int]:
    """Link the catalog images of ``folder`` to its prompts; return (linked, unmatched).

    Keys from the file content win over keys derived from the sidecar's file name; an
    image gets at most one prompt (the oldest matching one).
    """
    images = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.filename).where(CatalogImage.folder == str(folder))
        )
    ).all()
    prompts = (
        await session.execute(
            select(Prompt.id, Prompt.key, Prompt.source_path)
            .where(Prompt.folder == str(folder))
            .order_by(Prompt.id)
        )
    ).all()
    by_stem: dict[str, list[int]] = defaultdict(list)
    for image_id, filename in images:
        by_stem[_stem(filename)].append(image_id)

    links: dict[int, int] = {}
    used: set[int] = set()
    for keys in (
        [(pid, key.casefold()) for pid, key, _ in prompts],
        [(pid, sidecar_key(Path(path)).casefold()) for pid, _, path in prompts],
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
    return len(links), len(prompts) - len(used)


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
) -> PromptImportProgress:
    """Read the sidecars of ``roots`` (default: every catalog folder) and link them.

    Each folder is committed on its own, so an interrupted import keeps what it did.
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
    progress.folders = len(folders)

    with ThreadPoolExecutor(workers, "yamm-prompt-import") as pool:
        for folder in folders:
            progress.current = str(folder)
            files = await asyncio.to_thread(sidecars_in, folder)
            sidecars = await asyncio.to_thread(lambda f=files: list(pool.map(read_sidecar_file, f)))
            async with session_factory() as session:
                if sidecars:
                    new, updated, same = await store_sidecars(session, folder, sidecars)
                    progress.new += new
                    progress.updated += updated
                    progress.unchanged += same
                linked, unmatched = await link_folder(session, folder)
                await session.commit()
            progress.files += len(sidecars)
            for sidecar in sidecars:
                if sidecar.error:
                    progress.error(sidecar.error)
                progress.ignored += sidecar.ignored
            progress.linked += linked
            progress.unmatched += unmatched
            progress.folders_done += 1
            progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    log.info("prompt import done: %s", progress)
    return progress
