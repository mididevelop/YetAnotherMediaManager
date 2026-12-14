"""Consistency check of a catalog against its folders (``yamm-catalog-audit``).

``yamm-catalog-check`` keeps the catalog's *files* in order (vanished and damaged files,
thumbnails). This audit looks for what drifts apart when files and folders are changed
outside YAMM, and for inconsistencies inside the database. It only reads and reports;
nothing is changed, moved or deleted.

* ``unlisted``: image/video files in a folder of the catalog that are not in the catalog
  (and were not removed from it on purpose; lower-quality variants of an export set whose
  preferred file is catalogued do not count)
* ``orphan_sidecar``: ``*.xmp`` files whose image no longer exists
* ``missing_file`` / ``damaged_file``: images flagged by the file check
* ``missing_original``: an upscaled image whose original file is gone (restoring is impossible)
* ``duplicate_path``: several catalog rows for one file that are not Darktable versions
* ``series``: series with fewer than two images, or whose cover is not one of them
* ``tag_closure``: tags without their own entry in the hierarchy index (hierarchical tag
  filters would not find their images)
* ``unpaired`` (a hint, not an error): a RAW file and the JPEG of the same name lie in one
  folder but are two catalog entries (joined in the UI: "zu Paar verbinden")
* ``unused_tag`` (a hint): tags that no image has, neither directly nor by a sub-tag

The JPEG of a RAW+JPEG pair belongs to its entry. RAW files count as media in catalogs
whose type has ``raw`` (with the ``raw`` extra), as for the import.

Only the folders that hold catalog images are scanned (not recursively).
"""

import argparse
import asyncio
import json
import os
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.catalog import unused_tags
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogRemoved,
    CatalogRemovedFile,
    CatalogSeries,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.catalogs import add_catalog_argument, cli_database, read_catalog
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config
from yamm.shared.database import create_engine, create_session_factory
from yamm.shared.export_sets import superseded
from yamm.shared.files import is_media
from yamm.shared.logging import configure_logging
from yamm.shared.raw import pair_companions, reads_raw

if TYPE_CHECKING:
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

#: examples kept per kind (the counts are complete)
SAMPLES = 20

UNLISTED = "unlisted"
ORPHAN_SIDECAR = "orphan_sidecar"
MISSING_FILE = "missing_file"
DAMAGED_FILE = "damaged_file"
MISSING_ORIGINAL = "missing_original"
DUPLICATE_PATH = "duplicate_path"
SERIES = "series"
TAG_CLOSURE = "tag_closure"
UNPAIRED = "unpaired"
UNUSED_TAG = "unused_tag"
#: kinds that only point at something (the audit stays clean)
HINTS = frozenset({UNPAIRED, UNUSED_TAG})

#: what each kind means, in the order of the report
DESCRIPTIONS = {
    UNLISTED: "Dateien im Ordner, die nicht im Katalog sind",
    ORPHAN_SIDECAR: "XMP-Dateien ohne Bild",
    MISSING_FILE: "Katalogbilder ohne Datei (yamm-catalog-check hat sie markiert)",
    DAMAGED_FILE: "beschädigte Bilddateien (yamm-catalog-check hat sie markiert)",
    MISSING_ORIGINAL: "hochskalierte Bilder, deren Original fehlt",
    DUPLICATE_PATH: "mehrere Katalogeinträge für dieselbe Datei",
    SERIES: "Serien mit weniger als zwei Bildern oder fremdem Titelbild",
    TAG_CLOSURE: "Tags ohne Eintrag in der Hierarchie",
    UNPAIRED: "Hinweis: RAW-Datei und JPEG gleichen Namens als zwei Einträge",
    UNUSED_TAG: "Hinweis: Tags ohne Bilder",
}


@dataclass(slots=True)
class Finding:
    """One kind of inconsistency: how many, and some examples."""

    kind: str
    count: int = 0
    samples: list[str] = field(default_factory=list)

    def add(self, item: str, limit: int = SAMPLES) -> None:
        """Count ``item`` and keep it as an example while there is room."""
        self.count += 1
        if len(self.samples) < limit:
            self.samples.append(item)


@dataclass(slots=True)
class AuditReport:
    """Result of an audit."""

    images: int = 0
    folders: int = 0
    seconds: float = 0.0
    findings: dict[str, Finding] = field(default_factory=dict)

    def finding(self, kind: str) -> Finding:
        """Return the finding of ``kind`` (created empty on first use)."""
        return self.findings.setdefault(kind, Finding(kind))

    @property
    def clean(self) -> bool:
        """Whether nothing was found (hints do not count)."""
        return not any(f.count for f in self.findings.values() if f.kind not in HINTS)


@dataclass(frozen=True, slots=True)
class FolderScan:
    """What one folder holds besides what the catalog knows."""

    unlisted: list[Path] = field(default_factory=list)
    orphan_sidecars: list[Path] = field(default_factory=list)
    #: RAW files whose JPEG of the same name is a catalog entry of its own
    unpaired: list[Path] = field(default_factory=list)


def scan_folder(
    folder: Path,
    known: set[str],
    removed: set[str],
    *,
    images: set[str] | None = None,
    raw: bool = False,
) -> FolderScan:
    """Return the unlisted media files and orphaned XMP files of ``folder`` (blocking).

    ``known`` are the paths of catalog images, of the originals of upscaled ones and of
    the JPEGs of RAW+JPEG pairs, ``removed`` the paths removed from the catalog on
    purpose, ``images`` the paths of catalog images alone (default: ``known``). RAW files
    are media with ``raw``.
    """
    images = known if images is None else images
    try:
        with os.scandir(folder) as entries:
            files = [Path(e.path) for e in entries if e.is_file() and not e.name.startswith(".")]
    except OSError:
        return FolderScan()
    media = [p for p in files if is_media(p, raw=raw)]
    names = {p.name.casefold() for p in files}
    stems = {p.stem.casefold() for p in media}
    unlisted = [p for p in media if str(p) not in known and str(p) not in removed]
    # a variant of an export set is skipped on purpose while its preferred file is catalogued
    variants = set(superseded([*unlisted, *(Path(k) for k in known if Path(k).parent == folder)]))
    orphans = []
    for xmp in (p for p in files if p.suffix.lower() == ".xmp"):
        image_name = xmp.name[: -len(".xmp")].casefold()  # "a.jpg" for a.jpg.xmp, "a" for a.xmp
        if image_name in names or image_name in stems:
            continue
        orphans.append(xmp)
    pairs = pair_companions(media).pairs if raw else {}
    unpaired = [r for r, j in pairs.items() if str(r) in images and str(j) in images]
    return FolderScan(
        sorted(p for p in unlisted if p not in variants), sorted(orphans), sorted(unpaired)
    )


async def database_findings(session: AsyncSession, report: AuditReport) -> None:
    """Find the inconsistencies of the database alone."""
    flagged = await session.execute(
        select(CatalogImage.path, CatalogImage.missing, CatalogImage.file_damage).where(
            CatalogImage.missing | CatalogImage.file_damage.is_not(None)
        )
    )
    for path, missing, damage in flagged:
        if missing:
            report.finding(MISSING_FILE).add(path)
        elif damage:
            report.finding(DAMAGED_FILE).add(f"{path} ({damage})")

    duplicates = await session.execute(
        select(CatalogImage.path, func.count())
        .where(CatalogImage.darktable_id.is_(None))
        .group_by(CatalogImage.path)
        .having(func.count() > 1)
    )
    for path, count in duplicates:
        report.finding(DUPLICATE_PATH).add(f"{path} ({count}×)")

    members = (
        select(CatalogImage.series_id, func.count().label("n"))
        .where(CatalogImage.series_id.is_not(None))
        .group_by(CatalogImage.series_id)
        .subquery()
    )
    cover_in_series = (
        select(CatalogImage.id)
        .where(CatalogImage.id == CatalogSeries.cover_id)
        .where(CatalogImage.series_id == CatalogSeries.id)
        .exists()
    )
    series = await session.execute(
        select(CatalogSeries.name, func.coalesce(members.c.n, 0), cover_in_series)
        .outerjoin(members, members.c.series_id == CatalogSeries.id)
        .where((func.coalesce(members.c.n, 0) < 2) | ~cover_in_series)
    )
    for name, count, _cover_ok in series:
        why = f"{count} Bilder" if count < 2 else "Titelbild gehört nicht zur Serie"
        report.finding(SERIES).add(f"{name}: {why}")

    own_entry = (
        select(CatalogTagClosure.ancestor_id)
        .where(CatalogTagClosure.ancestor_id == CatalogTag.id)
        .where(CatalogTagClosure.descendant_id == CatalogTag.id)
        .exists()
    )
    for (path,) in await session.execute(select(CatalogTag.path).where(~own_entry)):
        report.finding(TAG_CLOSURE).add(path)

    for path in await unused_tags(session):
        report.finding(UNUSED_TAG).add(path)


async def file_findings(session: AsyncSession, report: AuditReport, *, raw: bool = False) -> None:
    """Find the differences between the catalog and its folders (reads the file system).

    RAW files count as media with ``raw``.
    """
    rows = (
        await session.execute(
            select(
                CatalogImage.folder,
                CatalogImage.path,
                CatalogImage.original_path,
                CatalogImage.companion_path,
            )
        )
    ).all()
    removed = {
        p
        for (p,) in (
            await session.execute(
                select(CatalogRemovedFile.path).union(select(CatalogRemoved.path))
            )
        )
    }
    report.images = len(rows)
    by_folder: dict[str, set[str]] = defaultdict(set)
    entries: dict[str, set[str]] = defaultdict(set)
    originals: list[str] = []
    for folder, path, original, companion in rows:
        by_folder[folder].add(path)
        entries[folder].add(path)
        if original:
            by_folder[folder].add(original)
            originals.append(original)
        if companion:
            by_folder[str(Path(companion).parent)].add(companion)
    report.folders = len(by_folder)
    gone = await asyncio.to_thread(lambda: [o for o in originals if not Path(o).exists()])
    for original in sorted(gone):
        report.finding(MISSING_ORIGINAL).add(original)
    for folder, known in sorted(by_folder.items()):
        scan = await asyncio.to_thread(
            lambda folder=folder, known=known: scan_folder(
                Path(folder), known, removed, images=entries[folder], raw=raw
            )
        )
        for path in scan.unlisted:
            report.finding(UNLISTED).add(str(path))
        for path in scan.orphan_sidecars:
            report.finding(ORPHAN_SIDECAR).add(str(path))
        for path in scan.unpaired:
            report.finding(UNPAIRED).add(str(path))


async def audit_catalog(
    session_factory: async_sessionmaker[AsyncSession], *, files: bool = True, raw: bool = False
) -> AuditReport:
    """Check the catalog (``files=False``: only the database, no folder is read).

    ``raw``: RAW files are media (the catalog type has ``raw`` and the extra is there).
    """
    report = AuditReport()
    start = time.perf_counter()
    async with session_factory() as session:
        await database_findings(session, report)
        if files:
            await file_findings(session, report, raw=raw)
        else:
            report.images = await session.scalar(select(func.count(CatalogImage.id))) or 0
    report.seconds = round(time.perf_counter() - start, 1)
    return report


def format_report(report: AuditReport, limit: int = SAMPLES) -> str:
    """Return the report as text for the terminal (``limit`` examples per kind)."""
    lines = [
        f"{report.images} Bilder in {report.folders} Ordnern geprüft in {report.seconds} s",
    ]
    if report.clean:
        lines.append("Keine Auffälligkeiten.")  # hints may still follow
    for kind, text in DESCRIPTIONS.items():
        if not (found := report.findings.get(kind)) or not found.count:
            continue
        lines.append(f"\n{found.count} × {text}")
        lines.extend(f"  {sample}" for sample in found.samples[:limit])
        if found.count > min(limit, len(found.samples)):
            lines.append(f"  … und {found.count - min(limit, len(found.samples))} weitere")
    return "\n".join(lines)


def _iter_kinds(report: AuditReport) -> Iterable[tuple[str, Finding]]:
    return ((k, f) for k, f in report.findings.items() if f.count)


async def _main(settings: ThumbnailViewerSettings, *, files: bool) -> AuditReport:
    engine = create_engine(settings.database)
    try:
        name = make_url(settings.database.url).database or ""
        catalog = await read_catalog(engine, name, default=True)
        raw = reads_raw(catalog is None or has_feature(catalog, Feature.RAW))
        return await audit_catalog(create_session_factory(engine), files=files, raw=raw)
    finally:
        await engine.dispose()


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-catalog-audit``: compare the catalog with its folders (read-only).

    Exits with status 1 when something was found, so a script can react to it.
    """
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--no-files", action="store_true", help="only check the database")
    parser.add_argument("--limit", type=int, default=SAMPLES, help="examples per kind")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    add_catalog_argument(parser)
    args = parser.parse_args(argv)
    config = load_default_config()
    configure_logging(config.get("LogLevel", "WARNING"))
    settings = replace(
        ThumbnailViewerSettings.from_config(config), database=cli_database(config, args.catalog)
    )
    report = asyncio.run(_main(settings, files=not args.no_files))
    if args.json:
        data = asdict(report) | {"findings": [asdict(f) for _, f in _iter_kinds(report)]}
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(format_report(report, args.limit))
    sys.exit(0 if report.clean else 1)
