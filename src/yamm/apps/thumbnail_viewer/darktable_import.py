"""One-time import of an existing Darktable library into the YAMM catalog.

YAMM replaces Darktable: after the import the catalog owns all data. The import is
therefore strictly additive and safe to repeat (e.g. for images added in Darktable
meanwhile): it inserts images whose Darktable id is unknown, the tags they need and their
assignments. Existing images, tags (even renamed or deleted ones) and every edit made in
YAMM are never changed, and nothing is removed; only camera data and descriptive fields
that are still empty (``NULL``) in the catalog are filled. Darktable groups of new images
become series (:mod:`~yamm.apps.thumbnail_viewer.series`). Darktable itself is only read.
"""

import argparse
import asyncio
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from sqlalchemy import BigInteger, Float, and_, column, func, make_url, or_, select, update, values
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.darktable_manager.library import DarktableLibrary, snapshot
from yamm.apps.darktable_manager.models import DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.hierarchy import rebuild_hierarchy
from yamm.apps.thumbnail_viewer.locations import location_columns
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    GPS_DARKTABLE,
    SERIES_DARKTABLE,
    SOURCE_DARKTABLE,
    TAKEN_DARKTABLE,
    TEXT_FIELDS,
    CatalogImage,
    CatalogImageTag,
    CatalogRemoved,
    CatalogTag,
)
from yamm.apps.thumbnail_viewer.series import create_series, prune_series
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.catalogs import add_catalog_argument, cli_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import (
    DatabaseSettings,
    affected_rows,
    create_engine,
    create_session_factory,
    table_of,
)
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.files import is_raw
from yamm.shared.logging import configure_logging, get_logger
from yamm.shared.raw import is_companion_candidate

log = get_logger(__name__)

_CHUNK = 1000


@dataclass(frozen=True, slots=True)
class DarktableData:
    """Everything read from Darktable for one import."""

    images: list[DtImage]
    tags: list[DtTag]
    image_tags: list[ImageTag]


@dataclass(slots=True)
class DarktableImportProgress:
    """Live state of a Darktable import (``step``: snapshot, read, images, tags, links)."""

    step: str = "snapshot"
    #: images in Darktable (without the ones removed in YAMM) and how many are processed
    total: int = 0
    checked: int = 0
    imported: int = 0
    tags: int = 0
    image_tags_total: int = 0
    image_tags: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class ImportReport:
    """Outcome of an import."""

    images: int
    existing_images: int
    tags: int
    image_tags: int
    seconds: float
    #: images removed or deleted in YAMM, skipped
    removed: int = 0
    #: existing images whose empty camera/text fields were filled
    filled: int = 0
    #: series made from Darktable groups of new images
    series: int = 0
    #: new RAW images left out (catalog type without ``raw``)
    skipped_raw: int = 0
    #: Darktable groups of a RAW file and its JPEG that became one entry
    paired: int = 0
    #: files of such pairs whose JPEG had another rating (the RAW file's was kept)
    pair_conflicts: tuple[str, ...] = ()


def read_darktable(lib: DarktableLibrary) -> DarktableData:
    """Read images, user tags (with completed hierarchy) and assignments (blocking).

    Raises :class:`~yamm.apps.darktable_manager.library.DarktableError` if ``library.db``
    and ``data.db`` do not belong together.
    """
    lib.check_pairing()
    return DarktableData(
        images=list(lib.iter_images()),
        tags=complete_hierarchy(lib.tags()),
        image_tags=list(lib.iter_image_tags()),
    )


def darktable_pairs(images: Sequence[DtImage]) -> dict[int, DtImage]:
    """RAW+JPEG pairs among Darktable groups: RAW image id → its JPEG.

    A pair is a group of exactly two images: a RAW file and a JPEG of the same name
    (ignoring case) in the same folder. Groups with versions or more files give none.
    """
    groups: dict[int, list[DtImage]] = defaultdict(list)
    for img in images:
        groups[img.group_id or img.id].append(img)
    pairs: dict[int, DtImage] = {}
    for members in groups.values():
        if len(members) != 2:
            continue
        raws = [m for m in members if is_raw(Path(m.filename))]
        jpegs = [m for m in members if is_companion_candidate(Path(m.filename))]
        if len(raws) != 1 or len(jpegs) != 1:
            continue
        raw, jpeg = raws[0], jpegs[0]
        same_name = Path(raw.filename).stem.casefold() == Path(jpeg.filename).stem.casefold()
        if same_name and raw.local_path.parent == jpeg.local_path.parent:
            pairs[raw.id] = jpeg
    return pairs


def image_row(img: DtImage) -> dict[str, object]:
    """Return the catalog columns of a Darktable image."""
    return {
        "darktable_id": img.id,
        "path": str(img.local_path),
        "source_path": img.source_path,
        "folder": str(img.local_path.parent),
        "filename": img.filename,
        "version": img.version,
        "width": img.width,
        "height": img.height,
        "taken_at": img.taken_at,
        "taken_source": TAKEN_DARKTABLE if img.taken_at else None,
        "imported_at": img.imported_at,
        "changed_at": img.changed_at,
        "rating": img.rating,
        "rejected": img.rejected,
        "color_labels": [int(c) for c in img.color_labels],
        **location_columns(img.location, GPS_DARKTABLE if img.location else None),
        **_camera_row(img),
        **asdict(img.texts),
    }


def _camera_row(img: DtImage) -> dict[str, object]:
    cam = img.camera
    return {
        "camera_maker": cam.maker,
        "camera_model": cam.model,
        "lens": cam.lens,
        "exposure_time": cam.exposure_time,
        "aperture": cam.aperture,
        "iso": cam.iso,
        "focal_length": cam.focal_length,
    }


async def _fill_empty_fields(session: AsyncSession, images: list[DtImage]) -> int:
    """Fill camera data and descriptive fields that are still ``NULL`` in the catalog.

    Values set (or cleared to ``""``) in YAMM are kept. Returns the rows changed.
    """
    fields = (*CAMERA_FIELDS, *TEXT_FIELDS)
    rows = [
        (img.id, *(_camera_row(img) | asdict(img.texts)).values())
        for img in images
        if any(_camera_row(img).values()) or any(asdict(img.texts).values())
    ]
    if not rows:
        return 0
    table = table_of(CatalogImage)
    types = {c: table.c[c].type for c in fields}
    changed = 0
    for start in range(0, len(rows), _CHUNK):
        data = values(
            column("dt_id", BigInteger),
            *(column(f, types[f]) for f in fields),
            name="darktable_values",
        ).data(rows[start : start + _CHUNK])
        result = await session.execute(
            update(table)
            .where(
                table.c.darktable_id == data.c.dt_id,
                or_(*(and_(table.c[f].is_(None), data.c[f].is_not(None)) for f in fields)),
            )
            .values({f: func.coalesce(table.c[f], data.c[f]) for f in fields})
        )
        changed += affected_rows(result)
    return changed


async def _fill_locations(session: AsyncSession, images: list[DtImage]) -> int:
    """Give images whose position was never read Darktable's geotag (``specs/gps.md``).

    A position set or removed in YAMM (or read from the file) is kept.
    """
    rows = [(img.id, p.latitude, p.longitude, p.altitude) for img in images if (p := img.location)]
    table = table_of(CatalogImage)
    changed = 0
    for start in range(0, len(rows), _CHUNK):
        data = values(
            column("dt_id", BigInteger),
            column("lat", Float),
            column("lon", Float),
            column("alt", Float),
            name="darktable_positions",
        ).data(rows[start : start + _CHUNK])
        result = await session.execute(
            update(table)
            .where(table.c.darktable_id == data.c.dt_id, table.c.gps_source.is_(None))
            .values(
                gps_latitude=data.c.lat,
                gps_longitude=data.c.lon,
                gps_altitude=data.c.alt,
                gps_source=GPS_DARKTABLE,
            )
        )
        changed += affected_rows(result)
    return changed


async def _import_images(
    session: AsyncSession,
    images: list[DtImage],
    progress: DarktableImportProgress,
    companions: Mapping[int, DtImage] | None = None,
) -> dict[int, int]:
    """Insert unknown images; return Darktable id -> catalog id of the *new* ones.

    ``companions`` gives the JPEG of RAW images that become a pair.
    """
    companions = companions or {}
    new: dict[int, int] = {}
    for start in range(0, len(images), _CHUNK):
        rows = [
            image_row(img)
            | {"companion_path": str(c.local_path) if (c := companions.get(img.id)) else None}
            for img in images[start : start + _CHUNK]
        ]
        inserted = await session.execute(
            insert(CatalogImage)
            .values(rows)
            .on_conflict_do_nothing(index_elements=[CatalogImage.darktable_id])
            .returning(CatalogImage.darktable_id, CatalogImage.id)
        )
        new.update((dt, image) for dt, image in inserted if dt is not None)
        progress.checked = min(start + _CHUNK, len(images))
        progress.imported = len(new)
    return new


async def _import_groups(
    session: AsyncSession, images: list[DtImage], new_images: dict[int, int]
) -> int:
    """Make a series of every Darktable group with at least two new images.

    The group's leader is the cover (if new); the images are ordered by capture time.
    """
    groups: dict[int, list[DtImage]] = defaultdict(list)
    for img in images:
        if img.id in new_images:
            groups[img.group_id or img.id].append(img)
    created = 0
    for leader, members in groups.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda i: (i.taken_at or datetime.max, i.filename, i.version))
        ids = [new_images[i.id] for i in members]
        lead = next((i for i in members if i.id == leader), members[0])
        await create_series(
            session,
            ids,
            kind=SERIES_DARKTABLE,
            name=f"Darktable-Gruppe · {lead.filename}",
            cover_id=new_images[lead.id],
            ordered=True,
            prune=False,
        )
        created += 1
    if created:
        await prune_series(session)
    return created


async def _tag_ids(
    session: AsyncSession, tags: list[DtTag], needed: set[int], *, all_tags: bool
) -> tuple[dict[int, int], int]:
    """Map Darktable tags to catalog tags, creating missing ones; return (map, created).

    A tag is found by its Darktable id first (so renaming it in YAMM is kept), then by
    path (case-insensitive, so YAMM tags with the same name are reused). Missing tags are
    created if ``all_tags`` (first import) or if a new assignment needs them (with their
    parent levels), so tags deleted in YAMM do not come back without reason.
    """
    needed_paths = {t.path for t in tags if t.id in needed}
    wanted = [
        t
        for t in tags
        if all_tags or any(p == t.path or p.startswith(f"{t.path}|") for p in needed_paths)
    ]
    rows = await session.execute(
        select(CatalogTag.darktable_id, CatalogTag.id).where(
            CatalogTag.darktable_id.in_([t.id for t in wanted if t.id is not None])
        )
    )
    by_dt = {dt: tag_id for dt, tag_id in rows if dt is not None}
    rows = await session.execute(select(func.lower(CatalogTag.path), CatalogTag.id))
    by_path: dict[str, int] = dict(rows.all())
    created = 0
    for tag in wanted:
        if tag.id is not None and tag.id in by_dt:
            continue
        existing = by_path.get(tag.path.casefold())
        if existing is None:
            stmt = insert(CatalogTag).values(
                path=tag.path,
                name=tag.name,
                depth=tag.depth,
                darktable_id=tag.id,
                synonyms=list(tag.synonyms),
                user_created=False,
            )
            existing = (await session.execute(stmt.returning(CatalogTag.id))).scalar_one()
            by_path[tag.path.casefold()] = existing
            created += 1
        if tag.id is not None:
            by_dt[tag.id] = existing
    return by_dt, created


async def import_darktable(
    session: AsyncSession,
    data: DarktableData,
    progress: DarktableImportProgress | None = None,
    *,
    raw: bool = True,
) -> ImportReport:
    """Add the new images of ``data`` with their tags to the catalog (caller commits).

    ``progress`` is updated while it runs. Without ``raw`` (a catalog type without RAW
    files) new RAW images are left out and counted (``skipped_raw``); RAW images already
    in the catalog stay. With ``raw`` a Darktable group of a RAW file and its JPEG
    (:func:`darktable_pairs`) becomes one entry when both are new: the RAW image's data,
    the JPEG as companion with its tags added; a different JPEG rating is dropped and
    named (``pair_conflicts``). A JPEG that is a companion already counts as existing.
    """
    progress = progress or DarktableImportProgress()
    start = time.perf_counter()
    first = not await session.scalar(
        select(func.count()).where(CatalogImage.darktable_id.is_not(None))
    ) and not await session.scalar(select(func.count()).select_from(CatalogRemoved))
    # images removed or deleted in YAMM are not added again
    removed = set(await session.scalars(select(CatalogRemoved.darktable_id)))
    known_ids = set(
        await session.scalars(
            select(CatalogImage.darktable_id).where(CatalogImage.darktable_id.is_not(None))
        )
    )
    pairs = darktable_pairs(data.images) if raw else {}
    # a JPEG whose RAW file was removed stays out with it
    removed |= {jpeg.id for raw_id, jpeg in pairs.items() if raw_id in removed}
    images = [img for img in data.images if img.id not in removed]
    removed_count = len(data.images) - len(images)
    # JPEGs of pairs in the catalog are there already (as companions)
    companions = set(
        await session.scalars(
            select(CatalogImage.companion_path).where(CatalogImage.companion_path.is_not(None))
        )
    )
    as_companion = {
        i.id for i in images if i.id not in known_ids and str(i.local_path) in companions
    }
    images = [i for i in images if i.id not in as_companion]
    # new pairs: both images new; the JPEG becomes the RAW image's companion
    by_id = {img.id: img for img in images}
    pairs = {
        r: j
        for r, j in pairs.items()
        if r in by_id and j.id in by_id and r not in known_ids and j.id not in known_ids
    }
    conflicts = tuple(
        by_id[r].filename
        for r, j in pairs.items()
        if (j.rating, j.rejected) != (by_id[r].rating, by_id[r].rejected)
    )
    if conflicts:
        log.warning("JPEG ratings dropped for the RAW+JPEG pairs %s", ", ".join(conflicts))
    jpeg_ids = {j.id: r for r, j in pairs.items()}
    images = [img for img in images if img.id not in jpeg_ids]
    skipped_raw = 0
    if not raw:
        kept = [i for i in images if i.id in known_ids or not is_raw(Path(i.filename))]
        skipped_raw = len(images) - len(kept)
        if skipped_raw:
            log.warning("%d RAW images are not imported: the catalog type has none", skipped_raw)
        images = kept
    progress.step, progress.total = "images", len(images)
    new_images = await _import_images(session, images, progress, pairs)
    known = [i for i in images if i.id not in new_images]
    filled = await _fill_empty_fields(session, known) + await _fill_locations(session, known)
    series = await _import_groups(session, images, new_images)
    # the tags of a pair's JPEG belong to its entry
    links = [
        replace(link, image_id=jpeg_ids.get(link.image_id, link.image_id))
        for link in data.image_tags
    ]
    links = [link for link in links if link.image_id in new_images]
    progress.step = "tags"
    tag_map, new_tags = await _tag_ids(
        session, data.tags, {link.tag_id for link in links}, all_tags=first
    )
    progress.tags = new_tags
    if new_tags:
        await rebuild_hierarchy(session)
    rows = sorted(
        {
            (new_images[link.image_id], tag_map[link.tag_id])
            for link in links
            if link.tag_id in tag_map  # skips Darktable's internal tags
        }
    )
    progress.step, progress.image_tags_total = "links", len(rows)
    for chunk in range(0, len(rows), _CHUNK):
        await session.execute(
            insert(CatalogImageTag).on_conflict_do_nothing(),
            [
                {"image_id": i, "tag_id": t, "source": SOURCE_DARKTABLE}
                for i, t in rows[chunk : chunk + _CHUNK]
            ],
        )
        progress.image_tags = min(chunk + _CHUNK, len(rows))
    report = ImportReport(
        images=len(new_images),
        existing_images=len(images) - len(new_images) + len(as_companion),
        tags=new_tags,
        image_tags=len(rows),
        seconds=round(time.perf_counter() - start, 2),
        removed=removed_count,
        filled=filled,
        series=series,
        skipped_raw=skipped_raw,
        paired=len(pairs),
        pair_conflicts=conflicts,
    )
    progress.seconds = report.seconds
    log.info("darktable import: %s", report)
    return report


async def run_import(
    darktable: DarktableSettings,
    session_factory: async_sessionmaker[AsyncSession],
    progress: DarktableImportProgress | None = None,
    *,
    raw: bool = True,
) -> ImportReport:
    """Snapshot Darktable, read it (in a thread) and import it in one transaction.

    Without ``raw`` new RAW images are left out (:func:`import_darktable`).
    """
    progress = progress or DarktableImportProgress()
    copies = await asyncio.to_thread(snapshot, darktable.files, darktable.snapshot_dir)
    progress.step = "read"

    def read() -> DarktableData:
        with DarktableLibrary(copies, path_map=darktable.path_map) as lib:
            return read_darktable(lib)

    data = await asyncio.to_thread(read)
    async with session_factory() as session:
        report = await import_darktable(session, data, progress, raw=raw)
        progress.step = "commit"
        await session.commit()
    return report


async def _main(darktable: DarktableSettings, database: DatabaseSettings) -> ImportReport:
    engine = create_engine(database)
    try:
        name = make_url(database.url).database or ""
        catalog = await read_catalog(engine, name, default=True)
        raw = catalog is None or has_feature(catalog, Feature.RAW)
        report = await run_import(darktable, create_session_factory(engine), raw=raw)
        await analyze_changed(engine)
        return report
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-darktable-import``: one-time import of the Darktable library (additive)."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    add_catalog_argument(parser)
    args = parser.parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "INFO"))
    report = asyncio.run(
        _main(
            DarktableSettings.from_config(config),
            cli_database(config, args.catalog),
        )
    )
    print(
        f"{report.images} neue Bilder ({report.existing_images} schon im Katalog, "
        f"{report.removed} in YAMM entfernt, {report.filled} ergänzt), "
        f"{report.tags} neue Tags, {report.image_tags} Zuordnungen, {report.series} Serien "
        f"in {report.seconds} s"
    )
    if report.skipped_raw:
        print(f"{report.skipped_raw} RAW-Bilder übergangen: der Katalogtyp führt keine RAW-Dateien")
