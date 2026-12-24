"""Split numbered folders: at most ``limit`` images each, compacted from the back.

The numbered folders ``NN_name`` directly inside a parent folder (e.g. ``to_upscale/
01_general`` ... ``26_general``) are brought to at most ``limit`` images each:

1. A folder above the limit keeps its first images by name; the rest overflows.
2. The folders are filled in ascending order up to the limit, empty and half-full ones
   alike: first with the overflow, then with images taken from the last folders (their
   last names first). The last folders empty out (optionally deleted afterwards).
3. Overflow left over goes into new folders, numbered on from the highest number
   (``27_<name>``, same number width).

One folder (the *hotfolder*, e.g. the one new images arrive in) can be left out: it
neither gives nor takes images and its number is only used for numbering on. Only image
files directly in the folders move; an image moves with its sidecars (XMP, prompt JSON)
and with the images of the same name (``a.jpg``/``a.png`` variants, ``a_x2.jpg``
upscales), counted together as one group, so a folder can end slightly below the limit.
Sub-folders and other files stay where they are.

Each batch of groups is moved on disk, then in the catalog in one transaction
(:func:`~.relocate.relocate_files`); if the catalog refuses, the batch is moved back.
"""

import asyncio
import os
import re
import shutil
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.models import CatalogWatchFolder
from yamm.apps.thumbnail_viewer.moving import MoveError, undo
from yamm.apps.thumbnail_viewer.relocate import relocate_files
from yamm.apps.thumbnail_viewer.removal import STEM_SIDECARS
from yamm.shared.files import is_image, is_raw
from yamm.shared.logging import get_logger

log = get_logger(__name__)

NUMBERED = re.compile(r"^(\d+)_(.+)$")
#: upscaled files: ``bild_x2``, videos brought to a smaller side ``clip_x4_640``
_UPSCALED = re.compile(r"_x\d+(?:_\d+)?$", re.IGNORECASE)
#: groups moved (and committed) together
BATCH = 200


class SplitError(ValueError):
    """The folder cannot be split (no numbered folders, unknown hotfolder, ...)."""


@dataclass(frozen=True, slots=True)
class Group:
    """Image files of one name with their sidecars; they always move together."""

    key: str
    images: tuple[Path, ...]
    sidecars: tuple[Path, ...]

    @property
    def files(self) -> tuple[Path, ...]:
        """Every file of the group, the images first."""
        return (*self.images, *self.sidecars)


@dataclass(slots=True)
class Slot:
    """A numbered folder and the groups it holds while planning."""

    path: Path
    number: int
    groups: list[Group]
    before: int
    new: bool = False
    #: files that stay in it (no images of a group: orphan sidecars and the like)
    others: int = 0

    @property
    def count(self) -> int:
        """Images in it now."""
        return sum(len(g.images) for g in self.groups)


@dataclass(frozen=True, slots=True)
class Transfer:
    """A group and the folder it goes to."""

    group: Group
    source: Path
    target: Path


@dataclass(slots=True)
class SplitPlan:
    """The moves of a split and how the folders look afterwards."""

    parent: Path
    limit: int
    name: str
    hotfolder: Path | None
    slots: list[Slot]
    transfers: list[Transfer]

    @property
    def images(self) -> int:
        """Image files moved."""
        return sum(len(t.group.images) for t in self.transfers)

    @property
    def emptied(self) -> list[Slot]:
        """Existing folders without images afterwards."""
        return [s for s in self.slots if not s.new and s.count == 0]


@dataclass(slots=True)
class SplitProgress:
    """Groups moved so far."""

    total: int = 0
    done: int = 0
    #: image files moved, of them in the catalog, prompts of moved sidecars
    images: int = 0
    catalog: int = 0
    prompts: int = 0
    deleted: list[str] = field(default_factory=list)
    #: emptied folders that were not deleted because other files are left in them
    kept: list[str] = field(default_factory=list)


def numbered_folders(parent: Path) -> list[tuple[int, str, Path]]:
    """Return ``(number, name, path)`` of the ``NN_name`` folders in ``parent``, by number."""
    with os.scandir(parent) as entries:
        found = [
            (int(match[1]), match[2], Path(entry.path))
            for entry in entries
            if entry.is_dir() and (match := NUMBERED.match(entry.name))
        ]
    return sorted(found, key=lambda f: (f[0], f[2].name))


def _key(image: Path) -> str:
    return _UPSCALED.sub("", image.stem).casefold()


def groups_of(folder: Path) -> tuple[list[Group], int]:
    """Return the groups of the images in ``folder`` by name and the count of other files.

    The sidecars of an image are ``<name>.xmp|.json`` and ``<stem>.xmp|.json|.info.json``
    (as for deleting); images sharing a stem are in one group, so they take them along.
    A RAW file goes along with the group of its name (a RAW+JPEG pair counts as one
    image); RAW files without such a group stay.
    """
    listing: dict[str, Path] = {}
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_file():
                listing[entry.name.casefold()] = Path(entry.path)
    images = [p for p in listing.values() if is_image(p)]
    raws: dict[str, list[Path]] = {}
    for raw in sorted((p for p in listing.values() if is_raw(p)), key=lambda p: p.name.casefold()):
        raws.setdefault(_key(raw), []).append(raw)
    by_key: dict[str, list[Path]] = {}
    for image in sorted(images, key=lambda p: p.name.casefold()):
        by_key.setdefault(_key(image), []).append(image)
    groups = []
    used: set[Path] = set()
    for key in sorted(by_key):
        sidecars: list[Path] = []
        for raw in raws.get(key, []):  # moved like a sidecar, not counted
            used.add(raw)
            sidecars.append(raw)
            for name in (f"{raw.name}.xmp", f"{raw.name}.json"):
                sidecar = listing.get(name.casefold())
                if sidecar is not None and sidecar not in used:
                    used.add(sidecar)
                    sidecars.append(sidecar)
        for image in by_key[key]:
            names = [f"{image.name}.xmp", f"{image.name}.json"]
            names += [f"{image.stem}{suffix}" for suffix in STEM_SIDECARS]
            for name in names:
                sidecar = listing.get(name.casefold())
                if sidecar is not None and sidecar not in used and not is_image(sidecar):
                    used.add(sidecar)
                    sidecars.append(sidecar)
        groups.append(Group(key, tuple(by_key[key]), tuple(sidecars)))
    return groups, len(listing) - len(images) - len(used)


def _common_name(names: Sequence[str]) -> str:
    return Counter(names).most_common(1)[0][0]


def _overflow(slot: Slot, limit: int) -> list[Group]:
    """Keep the first groups up to ``limit`` in ``slot``; return the rest."""
    kept, count = 0, 0
    for group in slot.groups:
        if count + len(group.images) > limit and kept > 0:
            break
        kept += 1
        count += len(group.images)
    rest = slot.groups[kept:]
    del slot.groups[kept:]
    return rest


def plan_split(
    parent: Path, limit: int, name: str | None = None, hotfolder: Path | None = None
) -> SplitPlan:
    """Plan splitting the numbered folders of ``parent`` (blocking, nothing changes).

    ``name`` is the name part of new folders (default: the most common one).
    """
    if limit < 1:
        raise SplitError("the limit must be at least 1")
    folders = numbered_folders(parent)
    if not folders:
        raise SplitError(f"{parent} holds no numbered folders (NN_name)")
    if hotfolder is not None and hotfolder not in {f[2] for f in folders}:
        raise SplitError(f"{hotfolder} is no numbered folder of {parent}")
    name = (name or _common_name([f[1] for f in folders])).strip()
    if not name or "/" in name or "\\" in name:
        raise SplitError(f"no valid folder name: {name!r}")
    width = max(len(f[2].name.split("_", 1)[0]) for f in folders)
    slots = []
    for number, _, path in folders:
        if path == hotfolder:
            continue
        groups, others = groups_of(path)
        slot = Slot(path, number, groups, 0, others=others)
        slot.before = slot.count
        slots.append(slot)
    origin = {id(g): s.path for s in slots for g in s.groups}

    pool: list[Group] = []
    for slot in slots:
        pool += _overflow(slot, limit)

    back = len(slots) - 1
    for index, slot in enumerate(slots):
        while pool and slot.count + len(pool[0].images) <= limit:
            slot.groups.append(pool.pop(0))
        if pool:
            continue  # the next group does not fit: on to the next folder
        while True:
            while back > index and not slots[back].groups:
                back -= 1
            if back <= index:
                break
            source = slots[back]
            group = source.groups[-1]
            if slot.count + len(group.images) > limit:
                break
            slot.groups.append(source.groups.pop())
        if back <= index:
            break

    number = max(f[0] for f in folders)
    while pool:
        number += 1
        slot = Slot(parent / f"{number:0{width}d}_{name}", number, [], 0, new=True)
        slot.groups.append(pool.pop(0))
        while pool and slot.count + len(pool[0].images) <= limit:
            slot.groups.append(pool.pop(0))
        slots.append(slot)

    transfers = [
        Transfer(g, origin[id(g)], s.path)
        for s in slots
        for g in s.groups
        if origin[id(g)] != s.path
    ]
    return SplitPlan(parent, limit, name, hotfolder, slots, transfers)


def _move_batch(batch: Sequence[Transfer]) -> list[tuple[Path, Path]]:
    """Move the files of ``batch`` (blocking); a failure moves them back first."""
    done: list[tuple[Path, Path]] = []
    try:
        for transfer in batch:
            transfer.target.mkdir(exist_ok=True)
            for source in transfer.group.files:
                target = transfer.target / source.name
                if target.exists():
                    raise MoveError(f"{target} exists already")
                shutil.move(source, target)
                done.append((source, target))
    except BaseException:
        undo(done)
        raise
    return done


def _remove_empty(slots: Sequence[Slot], progress: SplitProgress) -> list[Path]:
    """Delete the emptied folders that hold nothing else (blocking)."""
    deleted = []
    for slot in slots:
        try:
            slot.path.rmdir()
        except OSError:
            progress.kept.append(str(slot.path))
            continue
        deleted.append(slot.path)
        progress.deleted.append(str(slot.path))
    return deleted


async def run_split(
    factory: async_sessionmaker[AsyncSession],
    plan: SplitPlan,
    *,
    delete_empty: bool = False,
    progress: SplitProgress | None = None,
    on_batch: Callable[[], None] | None = None,
) -> SplitProgress:
    """Carry out ``plan`` batch by batch; stops at the first failure (earlier batches stay)."""
    progress = progress or SplitProgress()
    progress.total = len(plan.transfers)
    for start in range(0, len(plan.transfers), BATCH):
        batch = plan.transfers[start : start + BATCH]
        done = await asyncio.to_thread(_move_batch, batch)
        files = [(str(s), str(t)) for s, t in done if is_image(s) or is_raw(s)]
        sidecars = [(str(s), str(t)) for s, t in done if not (is_image(s) or is_raw(s))]
        try:
            async with factory() as session:
                report = await relocate_files(session, files, sidecars)
                await session.commit()
        except BaseException:
            await asyncio.to_thread(undo, done)
            raise
        progress.done += len(batch)
        progress.images += sum(len(t.group.images) for t in batch)
        progress.catalog += report.images
        progress.prompts += report.prompts
        if on_batch is not None:
            on_batch()
    if delete_empty and plan.emptied:
        deleted = await asyncio.to_thread(_remove_empty, plan.emptied, progress)
        if deleted:
            async with factory() as session:
                await session.execute(
                    delete(CatalogWatchFolder).where(
                        CatalogWatchFolder.path.in_([str(p) for p in deleted])
                    )
                )
                await session.commit()
    log.info(
        "split %s: %d groups, %d images moved, %d folders deleted",
        plan.parent,
        progress.done,
        progress.images,
        len(progress.deleted),
    )
    return progress
