"""Export tags and prompts together with the image metadata: as JSON and XMP sidecars."""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.prompt_manager.queries import prompts_of_images
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    MissingMode,
    matching_images,
    tags_of_images,
)
from yamm.apps.thumbnail_viewer.locations import image_location, location_record
from yamm.apps.thumbnail_viewer.maintenance import default_workers
from yamm.apps.thumbnail_viewer.models import CAMERA_FIELDS, TEXT_FIELDS, CatalogImage
from yamm.apps.thumbnail_viewer.xmp import LABEL_NAMES, XmpMetadata, write_sidecar
from yamm.apps.upscaler.models import UpscaleResult
from yamm.shared.catalogs import add_catalog_argument, cli_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

FORMAT_VERSION = 1
_TAG_CHUNK = 5000
MAX_ERRORS = 50


async def _tags(session: AsyncSession, images: Sequence[CatalogImage]) -> dict[int, list[str]]:
    tags: dict[int, list[str]] = {}
    for start in range(0, len(images), _TAG_CHUNK):
        chunk = [i.id for i in images[start : start + _TAG_CHUNK]]
        tags |= {i: t.all for i, t in (await tags_of_images(session, chunk)).items()}
    return tags


def prompt_record(prompt: Prompt) -> dict[str, Any]:
    """Return the JSON export record of a prompt."""
    return {
        "effective": prompt.effective,
        "core": prompt.core,
        "starter": prompt.starter,
        "ending": prompt.ending,
        "negative": prompt.negative,
        "model": prompt.model,
        "sampler": prompt.sampler,
        "seed": prompt.seed,
        "steps": prompt.steps,
        "cfg_scale": prompt.cfg_scale,
        "generated_at": prompt.generated_at.isoformat() if prompt.generated_at else None,
        "source_path": prompt.source_path,
    }


def original_record(image: CatalogImage, upscale: UpscaleResult | None) -> dict[str, Any] | None:
    """Return the original of an image showing its upscaled file (``None`` otherwise)."""
    if image.original_path is None:
        return None
    return {
        "path": image.original_path,
        "filename": Path(image.original_path).name,
        "width": image.original_width,
        "height": image.original_height,
        "model": upscale.model if upscale else None,
        "scale": upscale.scale if upscale else None,
    }


def image_record(
    image: CatalogImage,
    tags: list[str],
    prompt: Prompt | None = None,
    upscale: UpscaleResult | None = None,
) -> dict[str, Any]:
    """Return the JSON export record of one image.

    For an image showing its upscaled file, ``path``, ``filename`` and the size describe
    that file and ``original`` the original (with the upscale model and factor).
    """
    return {
        "id": image.id,
        "path": image.path,
        "folder": image.folder,
        "filename": image.filename,
        "version": image.version,
        "width": image.width,
        "height": image.height,
        "taken_at": image.taken_at.isoformat() if image.taken_at else None,
        "taken_source": image.taken_source,
        "imported_at": image.imported_at.isoformat() if image.imported_at else None,
        "rating": image.rating,
        "rejected": image.rejected,
        "color_labels": [LABEL_NAMES[c] for c in image.color_labels if 0 <= c < len(LABEL_NAMES)],
        "tags": tags,
        "missing": image.missing,
        "darktable_id": image.darktable_id,
        "darktable_path": image.source_path if image.darktable_id is not None else None,
        "camera": {f: getattr(image, f) for f in CAMERA_FIELDS},
        "location": location_record(image),
        **{f: getattr(image, f) or None for f in TEXT_FIELDS},
        "prompt": prompt_record(prompt) if prompt else None,
        "original": original_record(image, upscale),
    }


@dataclass(frozen=True, slots=True)
class ExportedImage:
    """A catalog image with its export record and linked prompt."""

    image: CatalogImage
    record: dict[str, Any]
    prompt: Prompt | None


async def exported_images(
    session: AsyncSession, images: Sequence[CatalogImage]
) -> list[ExportedImage]:
    """Return the export records of ``images`` (in their order) with their prompts."""
    tags = await _tags(session, images)
    prompts = await prompts_of_images(session, [i.id for i in images])
    switched = [i.path for i in images if i.original_path]
    upscales = {
        r.output_path: r
        for r in await session.scalars(
            select(UpscaleResult).where(UpscaleResult.output_path.in_(switched))
        )
    }
    return [
        ExportedImage(
            i,
            image_record(i, tags.get(i.id, []), prompts.get(i.id), upscales.get(i.path)),
            prompts.get(i.id),
        )
        for i in images
    ]


async def export_json(
    session: AsyncSession, f: ImageFilter | None = None, image_ids: Sequence[int] = ()
) -> dict[str, Any]:
    """Return the JSON export document of the matching images."""
    images = await matching_images(session, f, image_ids)
    return {
        "format": "yamm-catalog-export",
        "version": FORMAT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "count": len(images),
        "images": [e.record for e in await exported_images(session, images)],
    }


@dataclass(slots=True)
class XmpExportProgress:
    """Live counters of an XMP export."""

    total: int = 0
    written: int = 0
    skipped_missing: int = 0
    failed: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _metadata(image: CatalogImage, tags: list[str], prompt: Prompt | None) -> XmpMetadata:
    return XmpMetadata(
        rating=image.rating,
        rejected=image.rejected,
        color_labels=tuple(image.color_labels),
        tags=tuple(tags),
        # an own description wins over the generation prompt
        description=image.description or (prompt.effective if prompt else None),
        title=image.title or None,
        creator=image.creator or None,
        publisher=image.publisher or None,
        rights=image.rights or None,
        notes=image.notes or None,
        location=image_location(image),
    )


async def export_xmp(
    session_factory: async_sessionmaker[AsyncSession],
    f: ImageFilter | None = None,
    image_ids: Sequence[int] = (),
    *,
    workers: int | None = None,
    progress: XmpExportProgress | None = None,
    cancel: CancelToken | None = None,
) -> XmpExportProgress:
    """Write (or merge into) the XMP sidecar of every matching image file.

    Several Darktable versions of one file share one sidecar; the lowest version wins.
    ``cancel`` stops the export between batches of 200 files.
    """
    progress = progress or XmpExportProgress()
    start = time.perf_counter()
    async with session_factory() as session:
        images = await matching_images(session, f, image_ids)
        tags = await _tags(session, images)
        prompts = await prompts_of_images(session, [i.id for i in images])
    per_file: dict[str, XmpMetadata] = {}
    for image in sorted(images, key=lambda i: i.version):
        if not image.missing:
            meta = _metadata(image, tags.get(image.id, []), prompts.get(image.id))
            per_file.setdefault(image.path, meta)
    progress.skipped_missing = len({i.path for i in images if i.missing} - set(per_file))
    progress.total = len(per_file)

    def write(item: tuple[str, XmpMetadata]) -> str | None:
        try:
            write_sidecar(Path(item[0]), item[1])
        except (OSError, ValueError) as exc:
            return f"{item[0]}: {exc}"
        return None

    with ThreadPoolExecutor(workers or default_workers(), "yamm-xmp-export") as pool:
        items = list(per_file.items())
        for start_at in range(0, len(items), 200):
            if cancel is not None:
                cancel.check()
            errors = await asyncio.to_thread(
                lambda chunk=items[start_at : start_at + 200]: list(pool.map(write, chunk))
            )
            for error in errors:
                if error is None:
                    progress.written += 1
                else:
                    progress.failed += 1
                    if len(progress.errors) < MAX_ERRORS:
                        progress.errors.append(error)
            progress.seconds = round(time.perf_counter() - start, 1)
    log.info("xmp export done: %s", progress)
    return progress


async def _main(args: argparse.Namespace, database: DatabaseSettings) -> None:
    engine = create_engine(database)
    factory = create_session_factory(engine)
    f = ImageFilter(
        tags=tuple(args.tag),
        match_all=not args.any,
        folder=args.folder,
        recursive=args.recursive,
        include_rejected=True,
        missing=MissingMode.SHOW,  # exported too, flagged with "missing": true
    )
    try:
        if args.xmp:
            catalog = await read_catalog(
                engine, make_url(database.url).database or "", default=True
            )
            if catalog is not None and catalog.protect_files:
                raise SystemExit(
                    f"catalog {catalog.name!r} protects its files: no XMP export (use --json)"
                )
        if args.json:
            async with factory() as session:
                document = await export_json(session, f)
            text = json.dumps(document, ensure_ascii=False, indent=1)
            if args.json == "-":
                sys.stdout.write(text + "\n")
            else:
                await asyncio.to_thread(Path(args.json).write_text, text + "\n", encoding="utf-8")
                print(f"{document['count']} Bilder → {args.json}", file=sys.stderr)
        if args.xmp:
            p = await export_xmp(factory, f)
            print(
                f"{p.written} XMP-Dateien geschrieben, {p.failed} Fehler, "
                f"{p.skipped_missing} fehlende Bilder übersprungen",
                file=sys.stderr,
            )
            for error in p.errors:
                print(f"  {error}", file=sys.stderr)
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-catalog-export``: export tags and metadata as JSON and/or XMP sidecars."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--json", metavar="FILE", help="write a JSON export ('-' = stdout)")
    parser.add_argument("--xmp", action="store_true", help="write/merge XMP sidecar files")
    parser.add_argument("--folder", help="only images in this folder")
    parser.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
    parser.add_argument("--tag", action="append", default=[], help="filter by tag (repeat)")
    parser.add_argument("--any", action="store_true", help="any of the tags instead of all")
    add_catalog_argument(parser)
    args = parser.parse_args(argv)
    if not args.json and not args.xmp:
        parser.error("choose --json FILE and/or --xmp")
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    asyncio.run(_main(args, cli_database(config, args.catalog)))
