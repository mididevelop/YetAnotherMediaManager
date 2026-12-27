"""Add the images of a folder to the catalog (images that never were in Darktable).

Size, capture date (EXIF ``DateTimeOriginal``, else the file's modification time until a
prompt's creation date replaces it), camera, lens and exposure come from the file;
rating, color labels, reject flag, tags and the descriptive fields (title, description,
creator, publisher, rights, notes) from an XMP sidecar if one exists, so data exported
by YAMM or another DAM tool comes back; prompt sidecars (``*.json``) next to the images
are read and linked afterwards. Files already in the catalog are skipped, which makes a repeated
import cheap and safe; so are the PNG/WebP variants of an image in a Tornado export set
(:mod:`yamm.shared.export_sets`). The folder watch (:mod:`.watch`) imports only the new
files it found (``files``).
"""

import asyncio
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from itertools import batched
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.prompt_manager.importer import import_prompts
from yamm.apps.thumbnail_viewer.maintenance import default_workers
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    EXIF_FIELDS,
    GPS_EXIF,
    GPS_FIELDS,
    MEDIA_IMAGE,
    MEDIA_PDF,
    MEDIA_VIDEO,
    SOURCE_USER,
    TAKEN_EXIF,
    TAKEN_FILE,
    TAKEN_PDF,
    TAKEN_VIDEO,
    TEXT_FIELDS,
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
)
from yamm.apps.thumbnail_viewer.pairing import (
    PictureData,
    attach_companion,
    catalog_pairs,
    make_raw_entry,
)
from yamm.apps.thumbnail_viewer.removal import remove_variants
from yamm.apps.thumbnail_viewer.tagging import TaggingError, ensure_tags, normalize_path
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar
from yamm.shared import pdf
from yamm.shared.exif import exif_camera, exif_date, exif_gps, location_fields
from yamm.shared.export_sets import drop_variants
from yamm.shared.files import file_sizes, is_pdf, is_raw, is_video, iter_media
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.raw import (
    RAW_MISSING,
    is_companion_candidate,
    pair_companions,
    raw_installed,
    read_raw,
)
from yamm.shared.video import VIDEO_MISSING, PlaybackPlan, probe, video_installed

log = get_logger(__name__)

CHUNK = 200


@dataclass(slots=True)
class FolderImportProgress:
    """Live counters of a folder import."""

    total: int = 0
    checked: int = 0
    imported: int = 0
    already_known: int = 0
    #: PNG/WebP copies of an image in an export set (not catalogued)
    variants: int = 0
    #: such copies imported earlier, now removed from the catalog
    variants_removed: int = 0
    with_sidecar: int = 0
    #: new videos a browser cannot play as they are (repack or encode them first)
    videos_to_convert: int = 0
    failed: int = 0
    #: camera RAW files left out (catalog type without ``raw`` or the extra missing)
    skipped_raw: int = 0
    #: RAW+JPEG pairs formed (new entries and entries already in the catalog)
    paired: int = 0
    #: names with several RAW files or JPEGs in one folder (no pair formed)
    ambiguous: int = 0
    #: RAW file and JPEG of a pair on disk that are two catalog entries
    unpaired: int = 0
    #: prompt sidecars read and images of the folder(s) linked to a prompt
    prompts: int = 0
    with_prompt: int = 0
    seconds: float = 0.0
    current: str | None = None


@dataclass(frozen=True, slots=True)
class _FileMeta:
    path: Path
    width: int | None = None
    height: int | None = None
    taken_at: datetime | None = None
    taken_source: str | None = None
    media_type: str = MEDIA_IMAGE
    duration: float | None = None
    #: what a browser needs to play a video (``PlaybackPlan``)
    playback: str | None = None
    sidecar: XmpMetadata | None = None
    error: str | None = None
    camera: dict[str, object] = field(default_factory=dict)
    #: the JPEG of a RAW+JPEG pair (:mod:`.pairing`)
    companion: Path | None = None

    def picture(self) -> PictureData:
        """Return what the file says about its picture, for :mod:`.pairing`."""
        tags = _valid_tags(self.sidecar.tags) if self.sidecar else []
        return PictureData(
            self.width, self.height, self.taken_at, self.taken_source, self.camera, tags
        )


def _read_video_meta(path: Path) -> _FileMeta:
    """Read size, length, creation date and sidecar metadata of one video (blocking)."""
    try:
        meta = probe(path)
        taken, source = meta.created_at, TAKEN_VIDEO
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except OSError as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(
        path,
        meta.width,
        meta.height,
        taken,
        source,
        MEDIA_VIDEO,
        meta.duration,
        meta.playback.value if meta.playback else None,
        read_sidecar(path),
        camera=location_fields(meta.location) if meta.location else {},
    )


def _read_pdf_meta(path: Path) -> _FileMeta:
    """Read the first page's size, creation date and sidecar metadata of a PDF (blocking)."""
    try:
        meta = pdf.probe(path)
        taken, source = meta.created_at, TAKEN_PDF
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except OSError as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(
        path, meta.width, meta.height, taken, source, MEDIA_PDF, sidecar=read_sidecar(path)
    )


def _read_raw_meta(path: Path) -> _FileMeta:
    """Read size, capture date, camera and sidecar metadata of a RAW file (blocking)."""
    try:
        info = read_raw(path)
    except OSError as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    taken, source = info.taken_at, TAKEN_EXIF
    if taken is None:
        taken, source = file_date(path), TAKEN_FILE
    return _FileMeta(
        path,
        info.width,
        info.height,
        taken,
        source,
        sidecar=read_sidecar(path),
        camera=info.camera,
    )


def read_file_meta(path: Path) -> _FileMeta:
    """Read size, capture date and sidecar metadata of one image, video or PDF (blocking).

    Without an EXIF date the file's modification time is used.
    """
    if is_video(path):
        return _read_video_meta(path)
    if is_pdf(path):
        return _read_pdf_meta(path)
    if is_raw(path):
        return _read_raw_meta(path)
    try:
        with Image.open(path) as img:
            width, height = img.size
            taken = exif_date(img)
            camera = exif_camera(img) | exif_gps(img)
        source = TAKEN_EXIF
        if taken is None:
            taken, source = file_date(path), TAKEN_FILE
    except (UnidentifiedImageError, OSError) as exc:
        return _FileMeta(path, error=f"{type(exc).__name__}: {exc}")
    return _FileMeta(path, width, height, taken, source, sidecar=read_sidecar(path), camera=camera)


def _merge_sidecars(lead: XmpMetadata | None, other: XmpMetadata | None) -> XmpMetadata | None:
    """Join two sidecars: the RAW file's wins rating, colours and texts; tags add up."""
    if lead is None or other is None:
        return lead or other
    return replace(lead, tags=tuple(dict.fromkeys((*lead.tags, *other.tags))))


def read_pair_meta(raw: Path, jpeg: Path) -> _FileMeta:
    """Read a RAW+JPEG pair: the RAW file's data, gaps filled from the JPEG (blocking)."""
    meta = read_file_meta(raw)
    if meta.error is not None:
        return meta
    other = read_file_meta(jpeg)
    if other.error is not None:
        log.warning("cannot read the JPEG of %s: %s", raw, other.error)
        return replace(meta, companion=jpeg)
    camera = {
        k: meta.camera.get(k) if meta.camera.get(k) is not None else other.camera.get(k)
        for k in CAMERA_FIELDS
    }
    # the position as a whole: the RAW file's, else the JPEG's
    located = meta if meta.camera.get("gps_latitude") is not None else other
    camera |= {k: located.camera.get(k) for k in GPS_FIELDS}
    taken, source = meta.taken_at, meta.taken_source
    if source == TAKEN_FILE and other.taken_source == TAKEN_EXIF:
        taken, source = other.taken_at, other.taken_source
    return replace(
        meta,
        width=meta.width or other.width,
        height=meta.height or other.height,
        taken_at=taken,
        taken_source=source,
        camera=camera,
        sidecar=_merge_sidecars(meta.sidecar, other.sidecar),
        companion=jpeg,
    )


def _pair_candidates(files: Sequence[Path], *, siblings: bool) -> list[Path]:
    """``files`` and, with ``siblings``, the RAW files and JPEGs next to them (blocking).

    The folder watch imports single new files: their partners may be on disk already.
    """
    if not siblings:
        return list(files)
    found = dict.fromkeys(files)
    folders = {p.parent for p in files if is_raw(p) or is_companion_candidate(p)}
    for folder in folders:
        try:
            entries = [p for p in folder.iterdir() if is_raw(p) or is_companion_candidate(p)]
        except OSError:
            continue
        found |= dict.fromkeys(p for p in entries if p.is_file())
    return list(found)


@dataclass(slots=True)
class _Pairs:
    """Pairs of one import: new ones to store and JPEGs that are no entry of their own."""

    new: dict[Path, Path] = field(default_factory=dict)
    companions: set[Path] = field(default_factory=set)


async def _pair_files(
    session: AsyncSession,
    files: Sequence[Path],
    pool: ThreadPoolExecutor,
    progress: FolderImportProgress,
    *,
    siblings: bool,
) -> _Pairs:
    """Find the RAW+JPEG pairs among ``files``; pair entries already in the catalog.

    A pair is new if neither file is in the catalog and the RAW file is imported now. A
    JPEG entry whose RAW file is imported now becomes the pair; a RAW entry gets its JPEG
    imported now. Pairs whose files are two entries stay as they are (``unpaired``).
    """
    candidates = await asyncio.to_thread(_pair_candidates, files, siblings=siblings)
    pairing = pair_companions(candidates)
    for name in pairing.ambiguous:
        log.info("no RAW+JPEG pair for %s: several files of that name", name)
    progress.ambiguous += len(pairing.ambiguous)
    importing = set(files)
    pairs = {r: j for r, j in pairing.pairs.items() if r in importing or j in importing}
    result = _Pairs()
    if not pairs:
        return result
    known = await catalog_pairs(session, pairs)
    convert: list[tuple[CatalogImage, Path]] = []
    attach: list[tuple[CatalogImage, Path]] = []
    for raw, jpeg in pairs.items():
        if str(jpeg) in known.by_companion:
            result.companions.add(jpeg)  # paired before
            continue
        raws, jpegs = known.by_path.get(str(raw), []), known.by_path.get(str(jpeg), [])
        if raws and jpegs:
            log.info("%s and %s are two catalog entries (no pair)", raw, jpeg)
            progress.unpaired += 1
        elif jpegs:
            if raw in importing and len(jpegs) == 1 and jpegs[0].original_path is None:
                convert.append((jpegs[0], raw))
                result.companions.add(jpeg)
        elif raws:
            if jpeg in importing and len(raws) == 1 and raws[0].companion_path is None:
                attach.append((raws[0], jpeg))
                result.companions.add(jpeg)
        elif raw in importing:
            result.new[raw] = jpeg
            result.companions.add(jpeg)
    paths = [raw for _, raw in convert] + [jpeg for _, jpeg in attach]
    metas = await asyncio.to_thread(lambda: list(pool.map(read_file_meta, paths)))
    by_path = {m.path: m for m in metas}
    for image, raw in convert:
        if (meta := by_path[raw]).error is not None:
            log.warning("cannot pair %s with %s: %s", image.path, raw, meta.error)
            result.companions.discard(Path(image.path))
            continue
        await make_raw_entry(session, image, raw, meta.picture())
        progress.paired += 1
    for image, jpeg in attach:
        meta = by_path[jpeg]
        data = meta.picture() if meta.error is None else PictureData()
        await attach_companion(session, image, jpeg, data)
        progress.paired += 1
    return result


def file_date(path: Path) -> datetime:
    """Return the modification time of ``path`` as local time (blocking)."""
    return datetime.fromtimestamp(path.stat().st_mtime).replace(microsecond=0)


def _valid_tags(tags: Sequence[str]) -> list[str]:
    """Normalised sidecar tags; Darktable's internal ``darktable|…`` tags are dropped."""
    valid = []
    for tag in tags:
        try:
            valid.append(normalize_path(tag))
        except TaggingError:
            continue
    return valid


def _sidecar_location(meta: _FileMeta, side: XmpMetadata) -> dict[str, object]:
    """Return the position and its source: the file's, else its sidecar's (``specs/gps.md``)."""
    if meta.camera.get("gps_latitude") is not None:
        return {"gps_source": GPS_EXIF}
    if side.location is not None:
        return location_fields(side.location) | {"gps_source": GPS_EXIF}
    return {"gps_source": None}


async def _store(session: AsyncSession, metas: Sequence[_FileMeta]) -> None:
    """Insert one chunk of images and their sidecar tags."""
    now = datetime.now()
    sizes = await asyncio.to_thread(file_sizes, [meta.path for meta in metas])
    rows = []
    for meta in metas:
        side = meta.sidecar or XmpMetadata()
        rows.append(
            {
                "darktable_id": None,
                "path": str(meta.path),
                "source_path": str(meta.path),
                "folder": str(meta.path.parent),
                "filename": meta.path.name,
                "version": 0,
                "width": meta.width,
                "height": meta.height,
                "file_size": sizes.get(meta.path),
                "taken_at": meta.taken_at,
                "taken_source": meta.taken_source,
                "media_type": meta.media_type,
                "duration": meta.duration,
                "video_playback": meta.playback,
                "companion_path": str(meta.companion) if meta.companion else None,
                "imported_at": now,
                "rating": side.rating,
                "rejected": side.rejected,
                "color_labels": list(side.color_labels),
                **dict.fromkeys(EXIF_FIELDS),  # videos carry no EXIF: same keys in every row
                **meta.camera,
                **_sidecar_location(meta, side),
                **{f: getattr(side, f) for f in TEXT_FIELDS},
            }
        )
    inserted = await session.execute(
        insert(CatalogImage).values(rows).returning(CatalogImage.path, CatalogImage.id)
    )
    ids = dict(inserted.all())
    companions = [str(m.companion) for m in metas if m.companion]
    await session.execute(
        delete(CatalogRemovedFile).where(CatalogRemovedFile.path.in_([*ids, *companions]))
    )
    links = []
    for meta in metas:
        if meta.sidecar and (tags := _valid_tags(meta.sidecar.tags)):
            image_id = ids[str(meta.path)]
            links.extend(
                {"image_id": image_id, "tag_id": tag.id} for tag in await ensure_tags(session, tags)
            )
    if links:
        await session.execute(
            insert(CatalogImageTag).on_conflict_do_nothing(),
            [link | {"source": SOURCE_USER} for link in links],
        )


async def import_folder(
    session_factory: async_sessionmaker[AsyncSession],
    folder: Path,
    *,
    recursive: bool = True,
    files: Sequence[Path] | None = None,
    workers: int | None = None,
    progress: FolderImportProgress | None = None,
    cancel: CancelToken | None = None,
    prompts: bool = True,
    raw: bool = False,
) -> FolderImportProgress:
    """Add all images below ``folder`` that are not in the catalog yet.

    Without ``prompts`` (a catalog type without prompts) no prompt sidecars are read.
    Camera RAW files are imported with ``raw`` (a catalog type with ``raw``) if the
    ``raw`` extra is installed; otherwise they are counted as ``skipped_raw``.

    With ``files`` only these images are imported (without looking for variants) and
    only their folders' prompt sidecars are read. Every chunk is committed on its own, so
    an interrupted import keeps what it added. ``cancel`` stops it while it walks the
    folders, between chunks and between the prompt folders (raising
    :class:`~yamm.shared.jobs.JobCancelledError`); the chunks done stay.
    """
    progress = progress or FolderImportProgress()
    start = time.perf_counter()
    given_files = files
    if files is None:
        files, variants = await asyncio.to_thread(
            lambda: drop_variants(
                iter_media(
                    folder,
                    recursive=recursive,
                    check=cancel.check if cancel else None,
                    raw=True,  # found to be counted when they are left out
                )
            )
        )
        prompt_roots, prompt_recursive = [folder], recursive
    else:
        given = files
        files, variants = await asyncio.to_thread(lambda: [p for p in given if p.is_file()]), []
        prompt_roots, prompt_recursive = sorted({p.parent for p in files}), False
    if not video_installed() and any(is_video(p) for p in files):
        log.warning("videos are not imported: %s", VIDEO_MISSING)
        files = [p for p in files if not is_video(p)]
    if not (raw and raw_installed()) and (skipped := [p for p in files if is_raw(p)]):
        reason = RAW_MISSING if raw else "the catalog type has no RAW files"
        log.warning("%d RAW files are not imported: %s", len(skipped), reason)
        progress.skipped_raw = len(skipped)
        files = [p for p in files if not is_raw(p)]
    with ThreadPoolExecutor(workers or default_workers(), "yamm-folder-import") as pool:
        pairs = _Pairs()
        if raw and raw_installed():
            async with session_factory() as session:
                pairs = await _pair_files(
                    session, files, pool, progress, siblings=given_files is not None
                )
                await session.commit()
            files = [p for p in files if p not in pairs.companions]
        progress.total = len(files)
        progress.variants = len(variants)

        def read(path: Path) -> _FileMeta:
            if (jpeg := pairs.new.get(path)) is not None:
                return read_pair_meta(path, jpeg)
            return read_file_meta(path)

        for chunk in batched(files, CHUNK, strict=False):
            if cancel is not None:
                cancel.check()
            progress.current = str(chunk[0])
            async with session_factory() as session:
                names = [str(p) for p in chunk]
                # originals of images switched to their upscaled file count as known
                # so do the JPEGs of RAW+JPEG pairs
                known = set()
                for column in (
                    CatalogImage.path,
                    CatalogImage.original_path,
                    CatalogImage.companion_path,
                ):
                    known |= set(await session.scalars(select(column).where(column.in_(names))))
                new = [p for p in chunk if str(p) not in known]
                metas = await asyncio.to_thread(lambda new=new: list(pool.map(read, new)))
                good = [m for m in metas if m.error is None]
                for meta in metas:
                    if meta.error:
                        log.warning("cannot import %s: %s", meta.path, meta.error)
                if good:
                    await _store(session, good)
                await session.commit()
            progress.checked += len(chunk)
            progress.already_known += len(chunk) - len(new)
            progress.imported += len(good)
            progress.paired += sum(m.companion is not None for m in good)
            progress.with_sidecar += sum(m.sidecar is not None for m in good)
            progress.videos_to_convert += sum(
                m.playback not in {None, PlaybackPlan.NATIVE} for m in good
            )
            progress.failed += len(metas) - len(good)
            progress.seconds = round(time.perf_counter() - start, 1)
    async with session_factory() as session:
        progress.variants_removed = await remove_variants(session)
    if prompts:
        progress.current = "Prompts"
        prompt_import = await import_prompts(
            session_factory, prompt_roots, recursive=prompt_recursive, cancel=cancel
        )
        progress.prompts = prompt_import.files - prompt_import.ignored
        progress.with_prompt = prompt_import.linked
    progress.seconds = round(time.perf_counter() - start, 1)
    progress.current = None
    log.info("folder import of %s done: %s", folder, progress)
    return progress
