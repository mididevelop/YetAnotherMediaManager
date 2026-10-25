"""Hotfolder: unpack archives and sort images into the numbered folders next to it.

A watched folder named ``hotfolder`` (only that name, in a catalog with the option
``catalog_info.hotfolder``) is not imported where it is. Its contents go into the
numbered folders ``NN_name`` of its parent (``to_upscale/hotfolder`` →
``to_upscale/01_general`` ...): the last folder is filled up to ``folder_limit`` images,
then new folders count on (``27_general``, the most common name part). Recognised
(``specs/zip.md``):

1. a plain zip with images (and their ``.json`` prompts) at its top level,
2. a media gallery backup: ``galleries/general/<name>.jpeg`` with ``<name>.info.json``,
3. a Tornado archive: ``<root>/img/.jpeg/<time>.jpeg`` with ``<root>/mdata/.json/<time>.json``
   (``meta`` too); only the JPEGs count, PNG/WebP copies and ``.txt`` stay in the zip,
4. images (with their ``.json`` prompts) lying in the hotfolder itself.

An image whose name is in one of the numbered folders already is a duplicate and left
out. A finished archive goes into ``_importiert`` inside the hotfolder, a Tornado archive
renamed after the first prompt (``Tornado_2026-07-09T14-06-47.zip``); an archive that
cannot be read stays and is reported. Files still being written (changed within the
watch's settle time) wait for the next check. Importing the placed images into the
catalog is left to the caller.
"""

import os
import re
import shutil
import time
import zipfile
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from yamm.apps.thumbnail_viewer.splitting import Group, groups_of, numbered_folders
from yamm.shared.files import is_image
from yamm.shared.logging import get_logger

log = get_logger(__name__)

HOTFOLDER = "hotfolder"
#: finished archives, inside the hotfolder
DONE_DIR = "_importiert"
#: archives are unpacked here first, inside the hotfolder
STAGING_DIR = ".entpacken"

_TORNADO_IMAGE = re.compile(r"^[^/]+/img/\.jpe?g/[^/]+\.jpe?g$", re.IGNORECASE)
_TORNADO_PROMPT = re.compile(r"^[^/]+/(?:mdata|meta)/\.json/[^/]+\.json$", re.IGNORECASE)
_GALLERY = re.compile(r"^galleries/general/[^/]+$", re.IGNORECASE)


class HotfolderError(ValueError):
    """The hotfolder or an archive cannot be processed (the message says why)."""


def is_hotfolder(folder: Path) -> bool:
    """Whether ``folder`` is a hotfolder by its name."""
    return folder.name.casefold() == HOTFOLDER


def in_hotfolder(path: Path) -> bool:
    """Whether ``path`` lies below a hotfolder (left to the hotfolder, not imported there)."""
    return any(part.casefold() == HOTFOLDER for part in path.parent.parts)


@dataclass(frozen=True, slots=True)
class Archive:
    """What to take out of a zip: ``(member, file name)`` pairs and its new name."""

    kind: str
    members: tuple[tuple[str, str], ...]
    #: name in ``_importiert``
    done_name: str


@dataclass(slots=True)
class HotfolderReport:
    """What a run did: images placed per numbered folder, archives done, problems."""

    placed: dict[Path, list[Path]] = field(default_factory=lambda: defaultdict(list))
    #: ``(old, new)`` of images (and sidecars) moved from the hotfolder itself
    moved: list[tuple[Path, Path]] = field(default_factory=list)
    archives: list[str] = field(default_factory=list)
    duplicates: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def images(self) -> int:
        """Images placed in numbered folders."""
        return sum(1 for files in self.placed.values() for f in files if is_image(f))


def _sidecar_of(name: str, stems: set[str]) -> bool:
    """Whether ``name`` is the ``.json``/``.info.json``/``.xmp`` of one of ``stems``."""
    lower = name.casefold()
    for suffix in (".info.json", ".json", ".xmp"):
        if lower.endswith(suffix):
            base = lower.removesuffix(suffix)
            return base in stems or PurePosixPath(base).stem in stems
    return False


def _take(names: Sequence[str]) -> list[tuple[str, str]]:
    """Images among ``names`` (zip members) with their sidecars, as (member, file name)."""
    files = [(n, PurePosixPath(n).name) for n in names if not n.endswith("/")]
    stems = {PurePosixPath(base).stem.casefold() for _, base in files if is_image(Path(base))}
    return [(n, b) for n, b in files if is_image(Path(b)) or _sidecar_of(b, stems)]


def classify(path: Path) -> Archive:
    """Recognise the kind of the zip at ``path`` and what to unpack (blocking)."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
    tornado = sorted(n for n in names if _TORNADO_IMAGE.match(n))
    if tornado:
        stems = {PurePosixPath(n).stem.casefold() for n in tornado}
        prompts = sorted(n for n in names if _TORNADO_PROMPT.match(n))
        members = [(n, PurePosixPath(n).name) for n in tornado]
        members += [
            (n, PurePosixPath(n).name) for n in prompts if PurePosixPath(n).stem.casefold() in stems
        ]
        first = PurePosixPath(prompts[0] if prompts else tornado[0]).stem
        return Archive("tornado", tuple(members), f"Tornado_{first}.zip")
    gallery = [n for n in names if _GALLERY.match(n)]
    if gallery:
        return Archive("gallery", tuple(_take(gallery)), path.name)
    top = [n for n in names if "/" not in n.rstrip("/")]
    members = _take(top)
    if any(is_image(Path(b)) for _, b in members):
        return Archive("plain", tuple(members), path.name)
    raise HotfolderError(f"{path.name}: no images in a known layout (see specs/zip.md)")


def _settled(path: Path, settle: float) -> bool:
    try:
        return path.stat().st_mtime <= time.time() - settle
    except OSError:
        return False


def pending(folder: Path, settle: float) -> list[Path]:
    """Return the archives and images directly in ``folder`` that are ready (blocking)."""
    found = []
    with os.scandir(folder) as entries:
        for entry in entries:
            path = Path(entry.path)
            if not entry.is_file() or not (path.suffix.lower() == ".zip" or is_image(path)):
                continue
            if _settled(path, settle):
                found.append(path)
    return sorted(found, key=lambda p: p.name.casefold())


class _Filler:
    """Places groups into the numbered folders: the last one up to the limit, then new ones."""

    def __init__(self, parent: Path, limit: int) -> None:
        folders = numbered_folders(parent)
        if not folders:
            raise HotfolderError(f"{parent} holds no numbered folders (NN_name) to fill")
        names = [f[1] for f in folders]
        self.parent = parent
        self.limit = limit
        self.name = max(set(names), key=names.count)
        self.width = max(len(f[2].name.split("_", 1)[0]) for f in folders)
        self.number, _, self.folder = folders[-1]
        self.known: set[str] = set()
        for _, _, path in folders:
            with os.scandir(path) as entries:
                self.known.update(e.name.casefold() for e in entries if e.is_file())
        self.count = sum(1 for n in os.listdir(self.folder) if is_image(Path(n)))

    def duplicate(self, group: Group) -> bool:
        """Whether an image of ``group`` is in a numbered folder already."""
        return any(i.name.casefold() in self.known for i in group.images)

    def place(self, group: Group, report: HotfolderReport) -> list[tuple[Path, Path]]:
        """Move the files of ``group`` into the current folder; return ``(old, new)``."""
        size = len(group.images)
        if self.count > 0 and self.count + size > self.limit:
            self.number += 1
            self.folder = self.parent / f"{self.number:0{self.width}d}_{self.name}"
            self.folder.mkdir()
            self.count = 0
        moves = []
        for source in group.files:
            target = self.folder / source.name
            if target.exists():
                raise HotfolderError(f"{target} exists already")
            shutil.move(source, target)
            moves.append((source, target))
            self.known.add(target.name.casefold())
            report.placed[self.folder].append(target)
        self.count += size
        return moves


def _unique(folder: Path, name: str) -> Path:
    """``folder/name``, with `` (2)``, `` (3)`` ... before the suffix if taken."""
    target = folder / name
    stem, suffix = Path(name).stem, Path(name).suffix
    number = 2
    while target.exists():
        target = folder / f"{stem} ({number}){suffix}"
        number += 1
    return target


def _unpack(path: Path, archive: Archive, staging: Path) -> None:
    """Extract the members of ``archive`` flat into the empty folder ``staging``."""
    with zipfile.ZipFile(path) as source:
        for member, name in archive.members:
            target = staging / name
            if target.exists():
                continue  # the same name twice in one archive: the first one counts
            with source.open(member) as data, target.open("wb") as out:
                shutil.copyfileobj(data, out)


def _sort(folder: Path, filler: _Filler, report: HotfolderReport, ready: set[Path] | None) -> None:
    """Place the groups of the images in ``folder`` (only ``ready`` ones, if given)."""
    groups, _ = groups_of(folder)
    for group in groups:
        if ready is not None and not all(i in ready for i in group.images):
            continue
        if filler.duplicate(group):
            report.duplicates += len(group.images)
            continue  # unpacked: goes with the staging folder; in the hotfolder: stays
        moves = filler.place(group, report)
        if ready is not None:
            report.moved += moves


def process(folder: Path, limit: int, settle: float) -> HotfolderReport:
    """Unpack and sort what is ready in the hotfolder ``folder`` (blocking)."""
    report = HotfolderReport()
    ready = pending(folder, settle)
    if not ready:
        return report
    filler = _Filler(folder.parent, limit)
    staging = folder / STAGING_DIR
    for path in (p for p in ready if p.suffix.lower() == ".zip"):
        shutil.rmtree(staging, ignore_errors=True)
        try:
            archive = classify(path)
            staging.mkdir()
            _unpack(path, archive, staging)
            _sort(staging, filler, report, None)
            done = folder / DONE_DIR
            done.mkdir(exist_ok=True)
            shutil.move(path, _unique(done, archive.done_name))
            report.archives.append(path.name)
            log.info("hotfolder: %s (%s) unpacked", path.name, archive.kind)
        except (zipfile.BadZipFile, OSError, HotfolderError) as exc:
            log.warning("hotfolder: %s: %s", path.name, exc)
            report.errors.append(f"{path.name}: {exc}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    images = {p for p in ready if is_image(p)}
    if images:
        _sort(folder, filler, report, images)
    return report
