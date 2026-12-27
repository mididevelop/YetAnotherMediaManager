"""Repair truncated catalog images (``POST /api/files/repair``, spec: reparieren).

The images the file check marked as truncated (``file_damage = truncated``) are decoded
tolerantly and written anew (:mod:`yamm.shared.repair`): cropped to the part the file
holds or rewritten with the filled part. The repaired file takes the place of the old
one under the same name, so tags, rating, texts, prompt, series and sidecars stay with
it; the old file goes into the trash folder (its sidecars stay, they belong to the
repaired file). The catalog image loses its damage mark, gets its new size and a line
in its notes saying what was done. Embeddings of a cropped image are dropped (the
next analysis computes them anew). Other images are skipped; a file that decodes
strictly by now just loses its mark.
"""

import asyncio
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import DAMAGE_TRUNCATED, CatalogImage
from yamm.apps.thumbnail_viewer.sizes import refresh_sizes
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash
from yamm.shared.repair import NotTruncatedError, Repaired, RepairError, RepairMode, repair_image

log = get_logger(__name__)


@dataclass(slots=True)
class RepairProgress:
    """Files repaired so far, skipped (not truncated), intact by now and failed (path → reason)."""

    total: int = 0
    done: int = 0
    repaired: int = 0
    #: of ``repaired``: cropped to the part the file holds
    cropped: int = 0
    skipped: int = 0
    #: marked truncated, but the file decodes strictly by now (mark removed)
    intact: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    #: catalog images whose file was repaired
    image_ids: list[int] = field(default_factory=list)


def temp_target(source: Path) -> Path:
    """Return the hidden file next to ``source`` the repaired image is written to first."""
    return source.with_name(f".{source.name}.repair.tmp")


def swap(source: Path, repaired: Path, trash_dir: Path) -> Path:
    """Move ``source`` into the trash and put ``repaired`` in its place (blocking).

    Returns where the old file went; if the swap fails, it is moved back.
    """
    trashed = move_group_to_trash([source], trash_dir)[source]
    try:
        shutil.copymode(trashed, repaired)
        os.replace(repaired, source)
    except OSError:
        shutil.move(trashed, source)
        raise
    return trashed


def note(repaired: Repaired, old_size: tuple[int, int], today: date) -> str:
    """Return the line the image's notes get about the repair."""
    day = today.isoformat()
    if repaired.cropped:
        width, height = old_size
        return (
            f"Repariert am {day}: die Datei war abgeschnitten; der fehlende Teil unten "
            f"({repaired.cropped} px) wurde entfernt, vorher {width} × {height}. "
            "Die alte Datei liegt im Papierkorb."
        )
    return (
        f"Repariert am {day}: die abgeschnittene Datei wurde neu geschrieben; der fehlende "
        "Teil bleibt als graue bzw. schwarze Fläche. Die alte Datei liegt im Papierkorb."
    )


def _with_note(notes: str | None, line: str) -> str:
    return f"{notes.rstrip()}\n{line}" if notes and notes.strip() else line


async def _store(session: AsyncSession, source: Path, repaired: Repaired, today: date) -> list[int]:
    """Update the catalog images of ``source`` after its repair; return their ids."""
    rows = list(await session.scalars(select(CatalogImage).where(CatalogImage.path == str(source))))
    for row in rows:
        old = (row.width or repaired.width, row.height or repaired.height + repaired.cropped)
        row.width, row.height = repaired.width, repaired.height
        row.file_damage = row.file_error = None
        row.notes = _with_note(row.notes, note(repaired, old, today))
    await refresh_sizes(session, [source])
    if repaired.cropped:
        await session.execute(delete(ImageEmbedding).where(ImageEmbedding.file_path == str(source)))
        await session.execute(
            delete(ImageClipEmbedding).where(
                ImageClipEmbedding.image_id.in_([row.id for row in rows])
            )
        )
    return [row.id for row in rows]


async def _clear_mark(session: AsyncSession, source: Path) -> None:
    rows = await session.scalars(select(CatalogImage).where(CatalogImage.path == str(source)))
    for row in rows:
        row.file_damage = row.file_error = None


async def repair_one(
    session_factory: async_sessionmaker[AsyncSession],
    source: Path,
    mode: RepairMode,
    trash_dir: Path,
    *,
    today: date | None = None,
) -> tuple[Repaired, list[int]]:
    """Repair the catalog file ``source`` in place; the old file goes into the trash.

    Raises :class:`NotTruncatedError` (after removing the mark) or :class:`RepairError`.
    """
    target = temp_target(source)
    await asyncio.to_thread(target.unlink, missing_ok=True)  # a leftover of a crash
    try:
        repaired = await asyncio.to_thread(repair_image, source, target, mode)
    except NotTruncatedError:
        async with session_factory() as session:
            await _clear_mark(session, source)
            await session.commit()
        raise
    try:
        trashed = await asyncio.to_thread(swap, source, target, trash_dir)
    except OSError as exc:
        await asyncio.to_thread(target.unlink, missing_ok=True)
        raise RepairError(f"kann die Datei nicht ersetzen: {exc}") from exc
    async with session_factory() as session:
        ids = await _store(session, source, repaired, today or date.today())
        await session.commit()
    log.info("repaired %s (%s, old file: %s)", source, mode.value, trashed)
    return repaired, ids


async def repair_images(
    session_factory: async_sessionmaker[AsyncSession],
    image_ids: Sequence[int],
    mode: RepairMode,
    trash_dir: Path,
    *,
    progress: RepairProgress | None = None,
) -> RepairProgress:
    """Repair the truncated files of these catalog images (others are skipped)."""
    progress = progress or RepairProgress()
    async with session_factory() as session:
        rows = (
            await session.execute(
                select(CatalogImage.path, CatalogImage.file_damage).where(
                    CatalogImage.id.in_(image_ids)
                )
            )
        ).all()
    paths = sorted({path for path, damage in rows if damage == DAMAGE_TRUNCATED})
    progress.skipped = len({path for path, _ in rows}) - len(paths)
    progress.total = len(paths)
    for path in paths:
        source = Path(path)
        try:
            if not await asyncio.to_thread(source.is_file):
                raise RepairError("die Datei fehlt")
            repaired, ids = await repair_one(session_factory, source, mode, trash_dir)
        except NotTruncatedError:
            progress.intact += 1
        except OSError as exc:
            progress.failed[path] = str(exc)
            log.warning("cannot repair %s: %s", path, exc)
        else:
            progress.repaired += 1
            progress.cropped += repaired.cropped > 0
            progress.image_ids.extend(ids)
        progress.done += 1
    return progress
