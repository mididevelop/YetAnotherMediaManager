"""Exchange catalog images between YAMM installations as a zip (``specs/austausch.md``).

An exchange archive holds the files of the images (the file the catalog shows, the JPEG
of a RAW+JPEG pair, the original of an upscaled image if wished) with their XMP sidecars
and prompt JSON below ``files/``, relative to the deepest folder they share, and the
manifest ``yamm-exchange.json``: the JSON export record of every image (tags, rating,
colour labels, texts, camera data, prompt) and where its files lie in the archive.

Importing unpacks the files below a target folder without ever overwriting a file: the
same file already there is used as it is, another file of the same name makes the image
take a free name (``a-001.jpg`` with ``a-001.jpg.xmp``, ``a-001.json``). The files are
imported like a folder (XMP sidecars, prompts, RAW+JPEG pairs), then the manifest's data
is laid over them: new catalog images get it as it is, images that were in the catalog
already only get what they lack (tags and colour labels added, rating and texts where
empty).
"""

import asyncio
import hashlib
import json
import os
import shutil
import stat
import time
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any, Final
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm import __version__
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, matching_images
from yamm.apps.thumbnail_viewer.exporting import exported_images
from yamm.apps.thumbnail_viewer.folder_import import FolderImportProgress, import_folder
from yamm.apps.thumbnail_viewer.locations import location_columns, removed_by_hand
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    GPS_EXCHANGE,
    SOURCE_USER,
    TAKEN_REPLACEABLE,
    TEXT_FIELDS,
    CatalogImage,
    CatalogImageTag,
)
from yamm.apps.thumbnail_viewer.removal import set_sidecars, sidecars_of
from yamm.apps.thumbnail_viewer.tagging import TaggingError, ensure_tags, normalize_path
from yamm.apps.thumbnail_viewer.xmp import LABEL_NAMES
from yamm.shared.files import is_raw
from yamm.shared.geo import GeoPoint, point_or_none
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.raw import raw_installed

log = get_logger(__name__)

FORMAT: Final = "yamm-exchange"
VERSION: Final = 1
MANIFEST: Final = "yamm-exchange.json"
FILES: Final = "files/"
#: sidecars are compressed; images and videos are stored (they are compressed already)
PACKED_SUFFIXES: Final = frozenset({".xmp", ".json", ".txt"})
#: largest manifest read (a manifest of 100 000 images is about 150 MB)
MAX_MANIFEST: Final = 512 * 1024 * 1024
#: free space left over after unpacking
FREE_MARGIN: Final = 256 * 1024 * 1024
#: free names tried for an image whose name is taken (``a-001`` … ``a-999``)
MAX_NAMES: Final = 1000
#: most error messages a job keeps
MAX_ERRORS: Final = 50
_CHUNK: Final = 1024 * 1024
_DB_CHUNK: Final = 1000

type CheckFn = Callable[[], None]


class ExchangeError(ValueError):
    """An archive is no exchange archive, is broken or does not fit where it should go."""


def _no_check() -> None:
    return None


# --- export ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PackItem:
    """One catalog image going into an archive, with its files."""

    record: dict[str, Any]
    file: Path
    companion: Path | None = None
    original: Path | None = None
    sidecars: tuple[Path, ...] = ()

    def paths(self) -> list[Path]:
        """Return every file of the image (media files first)."""
        media = [p for p in (self.file, self.companion, self.original) if p is not None]
        return [*media, *self.sidecars]


@dataclass(slots=True)
class ExportProgress:
    """Live counters of an export (``done``/``total`` files, as ``/api/jobs`` reads them)."""

    total: int = 0
    done: int = 0
    images: int = 0
    skipped_missing: int = 0
    bytes: int = 0
    current: str | None = None
    #: file name of the finished archive (for the download)
    archive: str | None = None
    seconds: float = 0.0


def _file(raw: str | None) -> Path | None:
    """Return ``raw`` as a path if it names an existing file (blocking)."""
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_file() else None


def _sidecars(media: Sequence[Path], prompt: Path | None) -> tuple[Path, ...]:
    """Return the XMP sidecars and prompt JSON of ``media`` and the prompt file (blocking)."""
    found: list[Path] = []
    for path in media:
        found += sidecars_of(path, set())
        found += set_sidecars(path)
    if prompt is not None:
        found.append(prompt)
    return tuple(p for p in dict.fromkeys(found) if p not in media)


def plan_item(
    image: CatalogImage, record: dict[str, Any], prompt: str | None, *, originals: bool
) -> PackItem | None:
    """Return the files of one image, ``None`` if its file is gone (blocking)."""
    file = _file(image.path)
    if file is None:
        return None
    companion = _file(image.companion_path)
    original = _file(image.original_path) if originals else None
    media = [p for p in (file, companion, original) if p is not None]
    return PackItem(record, file, companion, original, _sidecars(media, _file(prompt)))


async def plan_export(
    session: AsyncSession,
    f: ImageFilter | None = None,
    image_ids: Sequence[int] = (),
    *,
    originals: bool = False,
) -> tuple[list[PackItem], int]:
    """Return the images to pack and how many of them are missing on disk.

    Several Darktable versions of one file go in once (the lowest version).
    """
    images = await matching_images(session, f, image_ids)
    seen: set[str] = set()
    unique = []
    for image in sorted(images, key=lambda i: i.version):
        if image.path not in seen:
            seen.add(image.path)
            unique.append(image)
    order = {image.id: n for n, image in enumerate(images)}
    unique.sort(key=lambda i: order[i.id])
    exported = await exported_images(session, unique)

    def plan() -> list[PackItem | None]:
        return [
            None
            if e.image.missing
            else plan_item(
                e.image, e.record, e.prompt.source_path if e.prompt else None, originals=originals
            )
            for e in exported
        ]

    planned = await asyncio.to_thread(plan)
    items = [item for item in planned if item is not None]
    return items, len(planned) - len(items)


def common_root(paths: Iterable[Path]) -> Path:
    """Return the deepest folder holding all ``paths``."""
    folders = [str(p.parent) for p in paths]
    if not folders:
        raise ExchangeError("Keine Dateien zum Packen")
    return Path(os.path.commonpath(folders))


def _add(zf: ZipFile, path: Path, name: str, check: CheckFn) -> tuple[int, str]:
    """Copy ``path`` into the archive as ``name``; return its size and SHA-256 (blocking)."""
    info = ZipInfo.from_file(path, name, strict_timestamps=False)
    info.compress_type = ZIP_DEFLATED if path.suffix.lower() in PACKED_SUFFIXES else ZIP_STORED
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as source, zf.open(info, "w", force_zip64=True) as target:
        while chunk := source.read(_CHUNK):
            check()
            digest.update(chunk)
            target.write(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def write_archive(
    items: Sequence[PackItem],
    target: Path,
    *,
    catalog: str | None = None,
    progress: ExportProgress | None = None,
    check: CheckFn = _no_check,
) -> ExportProgress:
    """Write the exchange archive of ``items`` to ``target`` (blocking).

    The archive is written to ``target.part`` first and renamed when it is complete; on
    an error or when ``check`` raises, the part file is removed.
    """
    progress = progress or ExportProgress()
    start = time.perf_counter()
    root = common_root(p for item in items for p in item.paths())
    progress.total = len({p for item in items for p in item.paths()})
    part = target.with_name(f"{target.name}.part")
    names: dict[Path, str] = {}
    records: list[dict[str, Any]] = []
    try:
        with ZipFile(part, "w", allowZip64=True) as zf:
            for item in items:
                check()
                main: tuple[int, str] | None = None
                for path in item.paths():
                    if path in names:
                        continue
                    progress.current = path.name
                    name = path.relative_to(root).as_posix()
                    size, digest = _add(zf, path, FILES + name, check)
                    names[path] = name
                    progress.done += 1
                    progress.bytes += size
                    if path == item.file:
                        main = size, digest
                if main is None:  # the same file as an image before (cannot happen)
                    continue
                records.append(
                    item.record
                    | {
                        "archive": {
                            "file": names[item.file],
                            "size": main[0],
                            "sha256": main[1],
                            "companion": names[item.companion] if item.companion else None,
                            "original": names[item.original] if item.original else None,
                            "sidecars": [names[p] for p in item.sidecars],
                        }
                    }
                )
                progress.images += 1
            manifest = {
                "format": FORMAT,
                "version": VERSION,
                "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "yamm_version": __version__,
                "catalog": catalog,
                "count": len(records),
                "bytes": progress.bytes,
                "images": records,
            }
            text = json.dumps(manifest, ensure_ascii=False, indent=1)
            zf.writestr(MANIFEST, text, compress_type=ZIP_DEFLATED)
        part.replace(target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    progress.current = None
    progress.archive = target.name
    progress.seconds = round(time.perf_counter() - start, 1)
    return progress


# --- reading an archive --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ArchiveSummary:
    """What an exchange archive holds (shown before importing it)."""

    images: int
    bytes: int
    catalog: str | None
    exported_at: str | None
    yamm_version: str | None


def read_manifest(zf: ZipFile) -> dict[str, Any]:
    """Return the checked manifest of an exchange archive or raise :class:`ExchangeError`."""
    try:
        info = zf.getinfo(MANIFEST)
    except KeyError as exc:
        raise ExchangeError("Kein YAMM-Austauscharchiv (yamm-exchange.json fehlt)") from exc
    if info.file_size > MAX_MANIFEST:
        raise ExchangeError("Das Manifest des Archivs ist zu groß")
    try:
        manifest = json.loads(zf.read(info))
    except (ValueError, BadZipFile, OSError) as exc:
        raise ExchangeError(f"Das Manifest des Archivs ist kaputt: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ExchangeError("Kein YAMM-Austauscharchiv")
    version = manifest.get("version")
    if not isinstance(version, int) or version > VERSION:
        raise ExchangeError(
            f"Das Archiv hat Version {version}; diese YAMM-Version liest bis Version {VERSION}"
        )
    images = manifest.get("images")
    if not isinstance(images, list) or not all(
        isinstance(r, dict) and isinstance(r.get("archive"), dict) for r in images
    ):
        raise ExchangeError("Das Manifest des Archivs nennt keine Bilder")
    return manifest


def _open(archive: Path) -> ZipFile:
    try:
        return ZipFile(archive)
    except (BadZipFile, OSError) as exc:
        raise ExchangeError(f"{archive.name}: kein lesbares Zip-Archiv ({exc})") from exc


def summarise(archive: Path) -> ArchiveSummary:
    """Return what the exchange archive ``archive`` holds (blocking)."""
    with _open(archive) as zf:
        manifest = read_manifest(zf)
        size = sum(i.file_size for i in zf.infolist() if i.filename.startswith(FILES))
    return ArchiveSummary(
        images=len(manifest["images"]),
        bytes=size,
        catalog=manifest.get("catalog"),
        exported_at=manifest.get("exported_at"),
        yamm_version=manifest.get("yamm_version"),
    )


def member_path(name: str) -> PurePosixPath:
    """Return the path below the target folder of the archive member ``files/<name>``.

    Absolute names, ``..``, back-slashes and drive letters are refused.
    """
    relative = PurePosixPath(name)
    if (
        not name
        or "\\" in name
        or "\x00" in name
        or relative.is_absolute()
        or any(part in {"", ".", ".."} or ":" in part for part in name.split("/"))
    ):
        raise ExchangeError(f"Unzulässiger Name im Archiv: {name!r}")
    return relative


# --- placing the files ---------------------------------------------------------------------


@dataclass(slots=True)
class Placed:
    """Where the files of one image of the archive went."""

    record: dict[str, Any]
    file: Path
    companion: Path | None = None
    original: Path | None = None
    renamed: bool = False


@dataclass(slots=True)
class Plan:
    """Where every member goes and which members are already there."""

    targets: dict[str, Path] = field(default_factory=dict)
    reused: set[str] = field(default_factory=set)
    placed: list[Placed] = field(default_factory=list)

    def bytes_to_write(self, infos: dict[str, ZipInfo]) -> int:
        """Return the size of the files still to write."""
        return sum(infos[FILES + n].file_size for n in self.targets if n not in self.reused)


def _crc(path: Path) -> int:
    crc = 0
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK):
            crc = zlib.crc32(chunk, crc)
    return crc


def _members(archive: dict[str, Any]) -> list[str]:
    """Return the members of one image: its media files, then its sidecars."""
    names = [archive.get(key) for key in ("file", "companion", "original")]
    sidecars = archive.get("sidecars") or []
    if not isinstance(sidecars, list):
        raise ExchangeError("Das Manifest des Archivs ist kaputt (sidecars)")
    members = [n for n in [*names, *sidecars] if n is not None]
    if not all(isinstance(n, str) for n in members) or not isinstance(archive.get("file"), str):
        raise ExchangeError("Das Manifest des Archivs ist kaputt (Dateinamen)")
    return list(dict.fromkeys(members))


def renamed(name: str, stems: Sequence[str], number: int) -> str:
    """Return ``name`` with the longest of ``stems`` it starts with numbered.

    ``a.jpg.xmp`` with the stem ``a`` becomes ``a-001.jpg.xmp``; a name starting with
    none of the stems gets the number before its first dot.
    """
    path = PurePosixPath(name)
    base = path.name
    folded = base.casefold()
    matching = [s for s in stems if folded.startswith(s.casefold())]
    stem = max(matching, key=len) if matching else base.split(".", 1)[0]
    new = f"{base[: len(stem)]}-{number:03d}{base[len(stem) :]}"
    return str(path.with_name(new))


def plan_placement(zf: ZipFile, manifest: dict[str, Any], target: Path) -> Plan:
    """Decide where every file of the archive goes below ``target`` (blocking).

    Nothing is overwritten: a file already there with the same size and CRC is used as
    it is; if any file of an image is taken by another file, the image takes the first
    free number for all its files.
    """
    infos = {i.filename: i for i in zf.infolist()}
    plan = Plan()
    planned: set[Path] = set()

    def info(name: str) -> ZipInfo:
        member_path(name)
        found = infos.get(FILES + name)
        if found is None:
            raise ExchangeError(f"Das Archiv ist unvollständig: {name} fehlt")
        if stat.S_ISLNK(found.external_attr >> 16) or found.is_dir():
            raise ExchangeError(f"Das Archiv enthält einen Verweis statt einer Datei: {name}")
        return found

    def state(name: str, path: Path) -> str:
        if path in planned:
            return "taken"
        if not path.exists() and not path.is_symlink():
            return "free"
        member = info(name)
        if path.is_file() and path.stat().st_size == member.file_size:
            if _crc(path) == member.CRC:
                return "same"
        return "taken"

    for record in manifest["images"]:
        archive = record["archive"]
        members = _members(archive)
        for name in members:
            info(name)
        stems = [
            PurePosixPath(archive[key]).stem
            for key in ("file", "companion", "original")
            if archive.get(key)
        ]
        open_members = [n for n in members if n not in plan.targets]
        states = {n: state(n, target / n) for n in open_members}
        was_renamed = False
        if all(s != "taken" for s in states.values()):
            for name in open_members:
                plan.targets[name] = target / name
                if states[name] == "same":
                    plan.reused.add(name)
        else:
            for number in range(1, MAX_NAMES):
                new = {n: target / renamed(n, stems, number) for n in open_members}
                if all(p not in planned and not p.exists() for p in new.values()):
                    plan.targets |= new
                    was_renamed = True
                    break
            else:
                raise ExchangeError(f"Kein freier Name für {archive['file']} in {target}")
        planned |= {plan.targets[n] for n in open_members}

        main, companion, original = (
            plan.targets[archive[key]] if archive.get(key) else None
            for key in ("file", "companion", "original")
        )
        assert main is not None
        plan.placed.append(Placed(record, main, companion, original, renamed=was_renamed))
    return plan


def _free_space(folder: Path) -> int:
    """Return the free bytes on the disk of ``folder`` (or its nearest existing parent)."""
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return shutil.disk_usage(folder).free


def _copy(source: IO[bytes], target: IO[bytes], check: CheckFn) -> None:
    while chunk := source.read(_CHUNK):
        check()
        target.write(chunk)


def _remove(written: Sequence[Path], created: Sequence[Path]) -> None:
    """Remove the files written and the folders created by an unpacking that failed."""
    for path in written:
        path.unlink(missing_ok=True)
    for folder in sorted(created, key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass


def _mkdirs(folder: Path, created: list[Path]) -> None:
    missing = []
    while not folder.exists():
        missing.append(folder)
        folder = folder.parent
    for path in reversed(missing):
        path.mkdir()
        created.append(path)


def unpack(
    zf: ZipFile, plan: Plan, progress: ImportProgress, check: CheckFn = _no_check
) -> list[Path]:
    """Write the files of ``plan`` (never overwriting one); return those written (blocking).

    A file keeps the modification time it has in the archive. On an error or when
    ``check`` raises, the files written and the folders created are removed again.
    """
    written: list[Path] = []
    created: list[Path] = []
    progress.phase, progress.total, progress.done = "unpack", len(plan.targets), 0
    try:
        for name, path in plan.targets.items():
            check()
            progress.current = path.name
            if name in plan.reused:
                progress.reused_files += 1
            else:
                info = zf.getinfo(FILES + name)
                _mkdirs(path.parent, created)
                with zf.open(info) as source, path.open("xb") as target:
                    written.append(path)
                    _copy(source, target, check)
                stamp = datetime(*info.date_time).timestamp()
                os.utime(path, (stamp, stamp))
            progress.done += 1
    except BaseException:
        _remove(written, created)
        raise
    return written


# --- import --------------------------------------------------------------------------------


@dataclass(slots=True)
class ImportProgress:
    """Live counters and result of importing an exchange archive."""

    phase: str = "read"
    total: int = 0
    done: int = 0
    current: str | None = None
    #: images in the archive
    images: int = 0
    #: new catalog images
    imported: int = 0
    #: images in the catalog already that got the archive's data added
    merged: int = 0
    #: images that took a free name (another file had theirs)
    renamed: int = 0
    #: files used as they were (the same file lay there already)
    reused_files: int = 0
    #: images not taken into the catalog (RAW or video without its extra, unreadable)
    skipped: int = 0
    target: str | None = None
    errors: list[str] = field(default_factory=list)
    seconds: float = 0.0


def _prepare(archive: Path, target: Path, progress: ImportProgress, check: CheckFn) -> list[Placed]:
    """Read, check and unpack ``archive`` below ``target`` (blocking)."""
    with _open(archive) as zf:
        manifest = read_manifest(zf)
        progress.images = len(manifest["images"])
        plan = plan_placement(zf, manifest, target)
        infos = {i.filename: i for i in zf.infolist()}
        needed = plan.bytes_to_write(infos)
        if needed + FREE_MARGIN > _free_space(target):
            raise ExchangeError(
                f"Zu wenig freier Platz in {target}: {needed // 2**20} MB werden gebraucht"
            )
        unpack(zf, plan, progress, check)
    progress.renamed = sum(p.renamed for p in plan.placed)
    return plan.placed


def _catalog_file(placed: Placed, *, raw: bool) -> Path:
    """Return the file that becomes the catalog image of ``placed``.

    Without RAW files in the catalog, the JPEG of a RAW+JPEG pair takes its place.
    """
    if is_raw(placed.file) and placed.companion is not None and not (raw and raw_installed()):
        return placed.companion
    return placed.file


async def _known(session: AsyncSession, paths: Sequence[str]) -> set[str]:
    known: set[str] = set()
    for start in range(0, len(paths), _DB_CHUNK):
        chunk = paths[start : start + _DB_CHUNK]
        known |= set(
            await session.scalars(select(CatalogImage.path).where(CatalogImage.path.in_(chunk)))
        )
    return known


def _tag_paths(record: dict[str, Any]) -> list[str]:
    paths = []
    for raw in record.get("tags") or []:
        try:
            paths.append(normalize_path(str(raw)))
        except TaggingError:
            continue
    return list(dict.fromkeys(paths))


def _labels(record: dict[str, Any]) -> list[int]:
    names = record.get("color_labels") or []
    return sorted({LABEL_NAMES.index(n) for n in names if n in LABEL_NAMES})


def _taken(record: dict[str, Any]) -> datetime | None:
    raw = record.get("taken_at")
    try:
        return datetime.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _set_new(image: CatalogImage, placed: Placed) -> None:
    """Give a new catalog image the data of its record (the record wins over XMP)."""
    record = placed.record
    rating = _int(record.get("rating"))
    image.rating = rating if rating is not None and 0 <= rating <= 5 else 0
    image.rejected = bool(record.get("rejected"))
    image.color_labels = _labels(record)
    for name in TEXT_FIELDS:
        value = record.get(name)
        setattr(image, name, value if isinstance(value, str) and value else None)
    taken = _taken(record)
    if taken is not None and (image.taken_at is None or image.taken_source in TAKEN_REPLACEABLE):
        image.taken_at = taken
        source = record.get("taken_source")
        image.taken_source = source if isinstance(source, str) else image.taken_source
    if placed.original is not None:
        original = record.get("original") or {}
        image.original_path = str(placed.original)
        image.original_width = _int(original.get("width"))
        image.original_height = _int(original.get("height"))


def _merge(image: CatalogImage, record: dict[str, Any]) -> None:
    """Add the data of a record that an image in the catalog lacks."""
    rating = _int(record.get("rating"))
    if not image.rating and not image.rejected and rating is not None and 0 < rating <= 5:
        image.rating = rating
    image.color_labels = sorted({*image.color_labels, *_labels(record)})
    for name in TEXT_FIELDS:
        value = record.get(name)
        if not getattr(image, name) and isinstance(value, str) and value:
            setattr(image, name, value)
    image.changed_at = datetime.now()


def _camera(image: CatalogImage, record: dict[str, Any]) -> None:
    camera = record.get("camera") or {}
    for name in CAMERA_FIELDS:
        value = camera.get(name)
        if value is not None and getattr(image, name) is None:
            setattr(image, name, value)


def _record_location(record: dict[str, Any]) -> GeoPoint | None:
    location = record.get("location")
    if not isinstance(location, dict):
        return None
    numbers = [location.get(k) for k in ("latitude", "longitude", "altitude")]
    lat, lon, alt = (
        v if isinstance(v, int | float) and not isinstance(v, bool) else None for v in numbers
    )
    return point_or_none(lat, lon, alt)


def _location(image: CatalogImage, record: dict[str, Any], *, new: bool) -> None:
    """Take the record's position: always for a new image, else only into a gap.

    A position removed by hand stays removed (``specs/gps.md``).
    """
    point = _record_location(record)
    if point is None or removed_by_hand(image):
        return
    if new or image.gps_latitude is None:
        for name, value in location_columns(point, GPS_EXCHANGE).items():
            setattr(image, name, value)


async def apply_records(
    session: AsyncSession, placed: Sequence[Placed], files: dict[int, Path], before: set[str]
) -> tuple[int, int, int]:
    """Lay the records over the catalog images of ``files`` (index into ``placed``).

    Return the counts of new images, merged images and images not in the catalog.
    """
    paths = [str(p) for p in files.values()]
    images: dict[str, CatalogImage] = {}
    for start in range(0, len(paths), _DB_CHUNK):
        chunk = paths[start : start + _DB_CHUNK]
        rows = await session.scalars(
            select(CatalogImage).where(CatalogImage.path.in_(chunk)).order_by(CatalogImage.version)
        )
        for row in rows:
            images.setdefault(row.path, row)
    all_tags = list(dict.fromkeys(t for p in placed for t in _tag_paths(p.record)))
    tags = await ensure_tags(session, all_tags)
    tag_ids = {path: tag.id for path, tag in zip(all_tags, tags, strict=True)}
    new = merged = missing = 0
    links: list[dict[str, object]] = []
    for index, path in files.items():
        image = images.get(str(path))
        if image is None:
            missing += 1
            continue
        record = placed[index].record
        if str(path) in before:
            _merge(image, record)
            merged += 1
        else:
            _set_new(image, placed[index])
            await session.execute(
                delete(CatalogImageTag).where(CatalogImageTag.image_id == image.id)
            )
            new += 1
        _camera(image, record)
        _location(image, record, new=str(path) not in before)
        ids = {tag_ids[t] for t in _tag_paths(record)}
        links += [{"image_id": image.id, "tag_id": t, "source": SOURCE_USER} for t in ids]
    for start in range(0, len(links), _DB_CHUNK):
        await session.execute(
            insert(CatalogImageTag).on_conflict_do_nothing(), links[start : start + _DB_CHUNK]
        )
    await session.commit()
    return new, merged, missing


async def import_archive(
    session_factory: async_sessionmaker[AsyncSession],
    archive: Path,
    target: Path,
    *,
    prompts: bool = True,
    raw: bool = False,
    workers: int | None = None,
    progress: ImportProgress | None = None,
    cancel: CancelToken | None = None,
) -> ImportProgress:
    """Unpack the exchange archive ``archive`` below ``target`` and take it into the catalog.

    ``prompts`` and ``raw`` are those of :func:`import_folder` (the catalog type's). A
    cancel while unpacking removes what this run wrote; once the files are unpacked they
    stay, and an import cancelled later keeps the images imported so far.
    """
    progress = progress or ImportProgress()
    start = time.perf_counter()
    progress.target = str(target)
    check = cancel.check if cancel is not None else _no_check
    placed = await asyncio.to_thread(_prepare, archive, target, progress, check)
    files = {n: _catalog_file(p, raw=raw) for n, p in enumerate(placed)}
    async with session_factory() as session:
        before = await _known(session, [str(p) for p in files.values()])
    progress.phase, progress.current = "import", None
    folder_progress = FolderImportProgress()
    await import_folder(
        session_factory,
        target,
        files=list(dict.fromkeys(files.values())),
        workers=workers,
        progress=folder_progress,
        cancel=cancel,
        prompts=prompts,
        raw=raw,
    )
    progress.phase = "metadata"
    async with session_factory() as session:
        new, merged, missing = await apply_records(session, placed, files, before)
    progress.imported, progress.merged, progress.skipped = new, merged, missing
    if missing:
        progress.errors.append(
            f"{missing} Dateien nicht in den Katalog aufgenommen (Format, RAW/Video ohne Extra)"
        )
    progress.phase, progress.current = "done", None
    progress.seconds = round(time.perf_counter() - start, 1)
    log.info("exchange import of %s into %s done: %s", archive, target, progress)
    return progress


def archive_name(catalog: str | None, now: datetime | None = None) -> str:
    """Return the file name of a new export (``yamm-<catalog>-<time>.zip``)."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in catalog or "katalog")
    return f"yamm-{safe}-{stamp}.zip"


def prune_old(folder: Path, max_age: float, now: float | None = None) -> int:
    """Delete files in ``folder`` older than ``max_age`` seconds; return how many (blocking)."""
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = list(folder.iterdir())
    except OSError:
        return 0
    for path in entries:
        try:
            if path.is_file() and now - path.stat().st_mtime > max_age:
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed
