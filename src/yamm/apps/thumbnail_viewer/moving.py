"""Move or rename folders and image files on disk, then their paths in the catalog.

``yamm-relocate --move SOURCE... TARGET`` works like ``mv``: several sources, or one
source into an existing folder, go into the folder ``TARGET`` under their names; a single
source whose ``TARGET`` does not exist yet is moved or renamed to it. A folder moves with
everything in it. An image file moves with its XMP and prompt sidecars (unless another
image of its folder shares them) and keeps its name, since sidecars and prompts are found
by name. A RAW file and the JPEG of the same name next to it (a RAW+JPEG pair) move
together with the sidecars of both, whichever of them is named. Nothing is overwritten.

Each move goes to disk first, then the catalog follows in one transaction
(:func:`~.relocate.relocate`, :func:`~.relocate.relocate_file`); if that fails, the
files are moved back. :func:`preview` runs the catalog part without touching any file
and rolls it back, so clashes show up before anything moves.
"""

import asyncio
import os
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.relocate import RelocateReport, relocate, relocate_file
from yamm.apps.thumbnail_viewer.removal import sidecars_of
from yamm.shared.files import is_media, is_raw
from yamm.shared.logging import get_logger
from yamm.shared.raw import is_companion_candidate, pair_companions

log = get_logger(__name__)


class MoveError(ValueError):
    """The sources cannot be moved to the target (missing, taken, not an image, ...)."""


@dataclass(frozen=True, slots=True)
class Move:
    """One folder or image file and where it goes."""

    source: Path
    target: Path
    file: bool = False
    #: ``(from, to)`` of the sidecars moved with an image file
    sidecars: tuple[tuple[Path, Path], ...] = ()
    #: ``(from, to)`` of the other file of a RAW+JPEG pair
    partner: tuple[Path, Path] | None = None

    @property
    def steps(self) -> list[tuple[Path, Path]]:
        """Every ``(from, to)`` on disk, the source first."""
        partner = [self.partner] if self.partner else []
        return [(self.source, self.target), *partner, *self.sidecars]


def _absolute(path: Path) -> Path:
    """Return ``path`` absolute and normalised, without resolving symbolic links."""
    return Path(os.path.abspath(path))


def pair_partner(image: Path) -> Path | None:
    """Return the other file of the RAW+JPEG pair ``image`` belongs to on disk (blocking)."""
    if not (is_raw(image) or is_companion_candidate(image)):
        return None
    try:
        siblings = [
            p
            for p in image.parent.iterdir()
            if (is_raw(p) or is_companion_candidate(p)) and p.is_file()
        ]
    except OSError:
        return None
    for raw, jpeg in pair_companions(siblings).pairs.items():
        if image in (raw, jpeg):
            return jpeg if image == raw else raw
    return None


def _image_move(source: Path, target: Path) -> Move:
    if not is_media(source, raw=True):
        raise MoveError(f"{source}: only folders and image files can be moved")
    if target.name != source.name:
        raise MoveError(
            f"{source}: image files keep their name (sidecars and prompts are found by name); "
            "rename its folder or move it into another one"
        )
    partner = pair_partner(source)
    moving = {source, partner} if partner else {source}
    staying = {
        p
        for p in source.parent.iterdir()
        if p.is_file() and is_media(p, raw=True) and p not in moving
    }
    found = [s for image in sorted(moving) for s in sidecars_of(image, staying)]
    sidecars = tuple((s, target.parent / s.name) for s in dict.fromkeys(found))
    partner_move = (partner, target.parent / partner.name) if partner else None
    for _, taken in [*sidecars, *([partner_move] if partner_move else [])]:
        if taken.exists():
            raise MoveError(f"{taken} exists already")
    return Move(source, target, file=True, sidecars=sidecars, partner=partner_move)


def plan_moves(sources: Sequence[Path], target: Path) -> list[Move]:
    """Check the sources and return their moves (blocking, nothing changes).

    Raises :class:`MoveError` for a missing source, a taken target, a folder moved into
    itself, a file that is no image or an image file that would be renamed.
    """
    if not sources:
        raise MoveError("give at least one folder or image file to move")
    target = _absolute(target)
    into = len(sources) > 1 or target.is_dir()
    if into and not target.is_dir():
        raise MoveError(f"{target} is no folder (several sources go into one)")
    if not into and not target.parent.is_dir():
        raise MoveError(f"{target.parent} does not exist")
    moves: list[Move] = []
    for raw in sources:
        source = _absolute(raw)
        if not source.exists():
            raise MoveError(f"{source} does not exist")
        destination = target / source.name if into else target
        if destination.exists():
            raise MoveError(f"{destination} exists already")
        if source.is_dir() and destination.is_relative_to(source):
            raise MoveError(f"{source} cannot be moved into itself")
        if any(destination == m.target for m in moves):
            raise MoveError(f"two sources would move to {destination}")
        moves.append(
            _image_move(source, destination) if source.is_file() else Move(source, destination)
        )
    return moves


def undo(done: Sequence[tuple[Path, Path]]) -> None:
    """Move ``(from, to)`` steps back, the last one first (blocking)."""
    for source, target in reversed(done):
        try:
            shutil.move(target, source)
        except OSError:
            log.exception("could not move %s back to %s", target, source)


def move_on_disk(move: Move) -> list[tuple[Path, Path]]:
    """Move the files of ``move``; return the steps done (blocking).

    A failed step moves the earlier ones back before the error is raised.
    """
    done: list[tuple[Path, Path]] = []
    try:
        for source, target in move.steps:
            if target.exists():
                raise MoveError(f"{target} exists already")
            shutil.move(source, target)
            done.append((source, target))
    except BaseException:
        undo(done)
        raise
    return done


async def _catalog(session: AsyncSession, move: Move) -> RelocateReport:
    """Move the catalog paths of ``move`` (the caller commits or rolls back)."""
    if move.file:
        sidecars = [(str(a), str(b)) for a, b in move.sidecars]
        report = await relocate_file(session, str(move.source), str(move.target), sidecars)
        if move.partner is not None:  # its entry, or the companion of the moved one
            partner = await relocate_file(session, str(move.partner[0]), str(move.partner[1]))
            report = replace(report, images=report.images + partner.images)
        return report
    # the files are where the move put them: images not found there were missing before
    return await relocate(session, str(move.source), str(move.target), force=True)


async def preview(
    factory: async_sessionmaker[AsyncSession], moves: Sequence[Move]
) -> list[RelocateReport]:
    """Run the catalog part of all ``moves`` and roll it back (no file is touched)."""
    async with factory() as session:
        reports = [await _catalog(session, move) for move in moves]
        await session.rollback()
    return reports


async def run_moves(
    factory: async_sessionmaker[AsyncSession], moves: Sequence[Move]
) -> list[RelocateReport]:
    """Move each folder or file on disk, then in the catalog (see the module docstring).

    Stops at the first failure; the moves before it stay done.
    """
    reports = []
    for move in moves:
        done = await asyncio.to_thread(move_on_disk, move)
        try:
            async with factory() as session:
                report = await _catalog(session, move)
                await session.commit()
        except BaseException:
            await asyncio.to_thread(undo, done)
            raise
        log.info("moved %s to %s", move.source, move.target)
        reports.append(report)
    return reports
