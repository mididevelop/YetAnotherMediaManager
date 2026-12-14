"""``yamm-catalog-audit``: catalog against folders, and inconsistencies in the database."""

from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.audit import (
    AuditReport,
    FolderScan,
    database_findings,
    file_findings,
    format_report,
    scan_folder,
)
from yamm.apps.thumbnail_viewer.catalog import unused_tags
from yamm.apps.thumbnail_viewer.models import (
    SERIES_CAMERA,
    CatalogImage,
    CatalogImageTag,
    CatalogRemovedFile,
    CatalogSeries,
    CatalogTag,
)
from yamm.apps.thumbnail_viewer.status_api import Level, tags_check
from yamm.apps.thumbnail_viewer.tagging import ensure_tags


def _image(folder: Path, name: str, **fields: object) -> CatalogImage:
    path = str(folder / name)
    return CatalogImage(path=path, source_path=path, folder=str(folder), filename=name, **fields)


def test_scan_folder_finds_unlisted_files_and_orphan_sidecars(tmp_path: Path) -> None:
    for name in ("a.jpg", "a.jpg.xmp", "b.jpg", "c.png", "gone.jpg.xmp", "d.xmp", "d.mp4", "e.txt"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / ".hidden.jpg").write_bytes(b"x")
    known = {str(tmp_path / "a.jpg")}
    removed = {str(tmp_path / "c.png")}
    scan = scan_folder(tmp_path, known, removed)
    # b.jpg and d.mp4 are not in the catalog; c.png was removed on purpose; d.xmp belongs to d.mp4
    assert scan == FolderScan([tmp_path / "b.jpg", tmp_path / "d.mp4"], [tmp_path / "gone.jpg.xmp"])
    assert scan_folder(tmp_path / "nothing", known, removed) == FolderScan()


def test_variants_of_export_sets_are_not_unlisted(tmp_path: Path) -> None:
    img = tmp_path / "set" / "img"
    (img / ".png").mkdir(parents=True)
    (img / "a.jpg").write_bytes(b"x")
    (img / ".png" / "a.png").write_bytes(b"x")
    scan = scan_folder(img / ".png", set(), set())
    assert scan.unlisted == [img / ".png" / "a.png"]  # the preferred a.jpg is not catalogued
    known = {str(img / "a.jpg")}
    assert scan_folder(img, known, set()).unlisted == []


async def test_audit_reports_what_drifted_apart(session: AsyncSession, tmp_path: Path) -> None:
    for name in ("a.jpg", "b.jpg", "c.jpg", "d_x2.jpg", "gone.jpg.xmp"):
        (tmp_path / name).write_bytes(b"x")
    session.add_all(
        [
            _image(tmp_path, "a.jpg"),
            _image(tmp_path, "a.jpg"),  # same file twice, no Darktable versions
            _image(tmp_path, "m.jpg", missing=True),
            _image(tmp_path, "z.jpg", file_damage="truncated"),
            _image(tmp_path, "d_x2.jpg", original_path=str(tmp_path / "d.jpg")),
        ]
    )
    await session.execute(insert(CatalogRemovedFile).values(path=str(tmp_path / "c.jpg")))
    lonely = CatalogSeries(name="Allein", kind=SERIES_CAMERA)
    session.add_all([lonely, CatalogTag(path="ohne|Hierarchie", name="Hierarchie")])
    await session.flush()
    member = await session.scalar(
        select(CatalogImage).where(CatalogImage.path == str(tmp_path / "m.jpg"))
    )
    assert member is not None
    member.series_id = lonely.id
    await session.flush()

    report = AuditReport()
    await database_findings(session, report)
    await file_findings(session, report)

    def found(kind: str) -> list[str]:
        return report.findings[kind].samples

    assert found("unlisted") == [str(tmp_path / "b.jpg")]
    assert found("orphan_sidecar") == [str(tmp_path / "gone.jpg.xmp")]
    assert found("missing_file") == [str(tmp_path / "m.jpg")]
    assert found("damaged_file") == [f"{tmp_path / 'z.jpg'} (truncated)"]
    assert found("missing_original") == [str(tmp_path / "d.jpg")]
    assert found("duplicate_path") == [f"{tmp_path / 'a.jpg'} (2×)"]
    assert found("series") == ["Allein: 1 Bilder"]
    assert "ohne|Hierarchie" in found("tag_closure")
    assert not report.clean and report.images == 5 and report.folders == 1
    text = format_report(report, limit=1)
    assert "Dateien im Ordner, die nicht im Katalog sind" in text and "b.jpg" in text


async def test_a_consistent_catalog_is_clean(session: AsyncSession, tmp_path: Path) -> None:
    (tmp_path / "a.jpg").write_bytes(b"x")
    (tmp_path / "a.jpg.xmp").write_bytes(b"x")
    session.add(_image(tmp_path, "a.jpg"))
    await session.flush()
    report = AuditReport()
    await file_findings(session, report)
    assert report.clean and report.images == 1
    assert "Keine Auffälligkeiten" in format_report(report)


async def test_unused_tags_are_only_a_hint(session: AsyncSession, tmp_path: Path) -> None:
    image = _image(tmp_path, "a.jpg")
    session.add(image)
    used, _, _ = await ensure_tags(session, ["Ort|Strand", "Ort|Wald", "Leer|Kind"])
    await session.flush()
    session.add(CatalogImageTag(image_id=image.id, tag_id=used.id, source="user"))
    await session.flush()

    # "Ort" has no image of its own, but its sub-tag has one
    assert await unused_tags(session) == ["Leer", "Leer|Kind", "Ort|Wald"]
    report = AuditReport()
    await database_findings(session, report)
    assert report.findings["unused_tag"].samples == ["Leer", "Leer|Kind", "Ort|Wald"]
    assert report.clean
    text = format_report(report)
    assert "Keine Auffälligkeiten" in text and "3 × Hinweis: Tags ohne Bilder" in text
    check = await tags_check(session)
    assert check.level is Level.OK
    assert check.detail == "5 Tags, 3 ohne Bilder: Leer, Leer|Kind, Ort|Wald"
