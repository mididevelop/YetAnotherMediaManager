"""Synchronise the catalog tables from a (snapshotted) Darktable library.

Darktable is the source of truth; the catalog is a derived, query-optimised copy. Every
sync is a full refresh inside the caller's transaction: tags and images are upserted by
their Darktable identity, rows that disappeared are removed, and the tag closure and
image-tag assignments are rebuilt.
"""

import argparse
import asyncio
import time
from dataclasses import dataclass

from sqlalchemy import BigInteger, Text, all_, bindparam, delete, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.darktable_manager.library import DarktableLibrary, snapshot
from yamm.apps.darktable_manager.models import DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.darktable_manager.tags import ancestors, complete_hierarchy
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.shared.config import load_default_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DarktableData:
    """Everything read from Darktable for one sync."""

    images: list[DtImage]
    tags: list[DtTag]
    image_tags: list[ImageTag]


@dataclass(frozen=True, slots=True)
class SyncReport:
    """Outcome of a catalog sync."""

    images: int
    tags: int
    image_tags: int
    removed_images: int
    removed_tags: int
    seconds: float


def read_darktable(lib: DarktableLibrary) -> DarktableData:
    """Read images, user tags (with completed hierarchy) and assignments (blocking)."""
    return DarktableData(
        images=list(lib.iter_images()),
        tags=complete_hierarchy(lib.tags()),
        image_tags=list(lib.iter_image_tags()),
    )


async def _sync_tags(session: AsyncSession, tags: list[DtTag]) -> tuple[dict[int, int], int]:
    """Upsert tags, rebuild parents and closure; return Darktable→catalog id map."""
    paths = [t.path for t in tags]
    removed = await session.execute(
        delete(CatalogTag).where(
            CatalogTag.path != all_(bindparam("paths", paths, type_=ARRAY(Text)))
        )
    )
    if tags:
        stmt = insert(CatalogTag)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CatalogTag.path],
                set_={c: stmt.excluded[c] for c in ("darktable_id", "name", "depth", "synonyms")},
            ),
            [
                {
                    "path": t.path,
                    "name": t.name,
                    "depth": t.depth,
                    "darktable_id": t.id,
                    "synonyms": list(t.synonyms),
                }
                for t in tags
            ],
        )
    ids = dict((await session.execute(select(CatalogTag.path, CatalogTag.id))).all())

    if tags:
        await session.execute(
            update(CatalogTag),
            [{"id": ids[t.path], "parent_id": ids.get(t.parent_path or "")} for t in tags],
        )
    await session.execute(delete(CatalogTagClosure))
    closure = [
        {"ancestor_id": ids[a], "descendant_id": ids[t.path], "depth": t.depth - i}
        for t in tags
        for i, a in enumerate([*ancestors(t.path), t.path])
    ]
    if closure:
        await session.execute(insert(CatalogTagClosure), closure)
    dt_map = {t.id: ids[t.path] for t in tags if t.id is not None}
    return dt_map, removed.rowcount or 0


def _image_row(img: DtImage) -> dict[str, object]:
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
        "imported_at": img.imported_at,
        "changed_at": img.changed_at,
        "rating": img.rating,
        "rejected": img.rejected,
        "color_labels": [int(c) for c in img.color_labels],
    }


async def _sync_images(session: AsyncSession, images: list[DtImage]) -> tuple[dict[int, int], int]:
    """Upsert images by Darktable id, drop vanished ones; return Darktable→catalog id map."""
    dt_ids = [img.id for img in images]
    removed = await session.execute(
        delete(CatalogImage).where(
            CatalogImage.darktable_id != all_(bindparam("ids", dt_ids, type_=ARRAY(BigInteger)))
        )
    )
    if images:
        stmt = insert(CatalogImage)
        columns = [c for c in _image_row(images[0]) if c != "darktable_id"]
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CatalogImage.darktable_id],
                set_={c: stmt.excluded[c] for c in columns} | {"synced_at": text("now()")},
            ),
            [_image_row(img) for img in images],
        )
    rows = await session.execute(select(CatalogImage.darktable_id, CatalogImage.id))
    return dict(rows.all()), removed.rowcount or 0


async def sync_catalog(session: AsyncSession, data: DarktableData) -> SyncReport:
    """Bring the catalog in line with ``data`` (caller commits)."""
    start = time.perf_counter()
    tag_map, removed_tags = await _sync_tags(session, data.tags)
    image_map, removed_images = await _sync_images(session, data.images)

    await session.execute(delete(CatalogImageTag))
    links = {
        (image_map[link.image_id], tag_map[link.tag_id])
        for link in data.image_tags
        if link.image_id in image_map and link.tag_id in tag_map  # skips internal tags
    }
    if links:
        await session.execute(
            insert(CatalogImageTag), [{"image_id": i, "tag_id": t} for i, t in sorted(links)]
        )
    report = SyncReport(
        images=len(image_map),
        tags=len(data.tags),
        image_tags=len(links),
        removed_images=removed_images,
        removed_tags=removed_tags,
        seconds=round(time.perf_counter() - start, 2),
    )
    log.info("catalog synced: %s", report)
    return report


async def run_sync(
    darktable: DarktableSettings, session_factory: async_sessionmaker[AsyncSession]
) -> SyncReport:
    """Snapshot Darktable, read it (in a thread) and sync the catalog in one transaction."""
    copies = await asyncio.to_thread(snapshot, darktable.files, darktable.snapshot_dir)

    def read() -> DarktableData:
        with DarktableLibrary(copies) as lib:
            return read_darktable(lib)

    data = await asyncio.to_thread(read)
    async with session_factory() as session, session.begin():
        return await sync_catalog(session, data)


async def _main(darktable: DarktableSettings, database: DatabaseSettings) -> SyncReport:
    engine = create_engine(database)
    try:
        return await run_sync(darktable, create_session_factory(engine))
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    """``yamm-darktable-sync``: import the Darktable library into the catalog."""
    argparse.ArgumentParser(description=main.__doc__).parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "INFO"))
    report = asyncio.run(
        _main(
            DarktableSettings.from_config(config),
            DatabaseSettings.from_config(config.get("Database", {})),
        )
    )
    print(
        f"{report.images} Bilder, {report.tags} Tags, {report.image_tags} Zuordnungen "
        f"(entfernt: {report.removed_images} Bilder, {report.removed_tags} Tags) "
        f"in {report.seconds} s"
    )
