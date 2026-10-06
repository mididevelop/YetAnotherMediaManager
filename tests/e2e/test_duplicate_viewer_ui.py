"""Duplicate viewer in the browser: pick folder, scan, trash duplicates."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from playwright.sync_api import Page, expect
from sqlalchemy import select

from tests.db import run_async
from tests.e2e.conftest import LiveServer, require_frontend
from tests.e2e.test_thumbnail_viewer_ui import _reset_catalog
from yamm.apps.darktable_manager.models import DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.duplicate_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.database import DatabaseSettings, create_engine

pytest.importorskip("numpy")

from tests.fakes import FakeCNN  # noqa: E402


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    root = tmp_path / "media"
    (root / "sub").mkdir(parents=True)
    Image.new("RGB", (160, 120), "red").save(root / "a1.png")  # larger: kept
    Image.new("RGB", (80, 60), "red").save(root / "sub" / "a2.png")
    Image.new("RGB", (160, 120), "blue").save(root / "b1.png")
    return root


@pytest.fixture
def server(
    e2e_database: DatabaseSettings,
    live_server: Callable[[FastAPI], LiveServer],
    media_root: Path,
    tmp_path: Path,
) -> LiveServer:
    require_frontend(FRONTEND_DIST)
    settings = DuplicateViewerSettings(
        database=e2e_database,
        roots=(media_root,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
    )
    return live_server(create_app(settings, cnn_factory=FakeCNN))  # type: ignore[arg-type]


def test_scan_and_trash_duplicates(page: Page, server: LiveServer, media_root: Path) -> None:
    page.goto(server.url)
    scan = page.get_by_role("button", name="Scannen")
    expect(scan).to_be_disabled()

    page.get_by_role("navigation", name="Ordner").get_by_title(str(media_root), exact=True).click()
    scan.click()

    summary = page.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 3 Bilder gescannt"))
    expect(summary).to_be_visible(timeout=30_000)  # first scan imports imagededup
    expect(page.get_by_text("Beste Qualität")).to_have_count(1)
    expect(page.get_by_text("3 Bilder indiziert")).to_be_visible()

    page.get_by_role("button", name="Alle außer bester markieren").click()
    expect(page.get_by_role("checkbox", name="a2.png zum Löschen markieren")).to_be_checked()

    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name=re.compile(r"^1 in Papierkorb")).click()

    expect(page.get_by_text("1 Datei(en) verschoben.")).to_be_visible()
    expect(page.get_by_text("Keine Duplikate gefunden.")).to_be_visible()
    assert not (media_root / "sub" / "a2.png").exists()
    assert (media_root / "a1.png").exists()


def test_scan_catalog_selection_and_trash_marks_missing(
    page: Page, server: LiveServer, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    files = {1: media_root / "a1.png", 2: media_root / "sub" / "a2.png", 3: media_root / "b1.png"}
    images = [
        DtImage(
            id=dt_id,
            film_id=1,
            filename=path.name,
            version=0,
            source_path=str(path),
            local_path=path,
            width=None,
            height=None,
            taken_at=None,
            imported_at=None,
            changed_at=None,
            rating=0,
            rejected=False,
            color_labels=(),
        )
        for dt_id, path in files.items()
    ]
    tags = complete_hierarchy([DtTag(1, "Farben|rot")])
    data = DarktableData(images, tags, [ImageTag(1, 1), ImageTag(2, 1)])
    run_async(_reset_catalog(e2e_database, data))

    page.goto(server.url)
    page.get_by_role("tab", name="Katalog").click()
    catalog = page.get_by_role("navigation", name="Katalog")
    catalog.get_by_role("checkbox").first.check()  # Farben (incl. Farben|rot)
    expect(page.get_by_text("Katalog: alle Ordner · Tags: Farben")).to_be_visible()

    page.get_by_role("button", name="Scannen").click()
    summary = page.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 2 Bilder gescannt"))
    expect(summary).to_be_visible(timeout=30_000)
    expect(page.get_by_text("(2 neu analysiert)")).to_be_visible()
    # the group opens in the thumbnail viewer's catalog (default port 8001 on this host)
    link = page.get_by_role("link", name="Im Katalog zeigen ↗")
    expect(link).to_have_attribute("href", re.compile(r"^http://127\.0\.0\.1:8001/\?path=.+&path="))

    page.get_by_role("button", name="Alle außer bester markieren").click()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name=re.compile(r"^1 in Papierkorb")).click()
    expect(page.get_by_text("1 Datei(en) verschoben.")).to_be_visible()

    assert run_async(_missing_names(e2e_database)) == ["a2.png"]
    run_async(_reset_catalog(e2e_database, DarktableData([], [], [])))


async def _missing_names(db: DatabaseSettings) -> list[str]:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                select(CatalogImage.filename).where(CatalogImage.missing.is_(True))
            )
            return sorted(rows.scalars())
    finally:
        await engine.dispose()


def test_link_from_the_thumbnail_viewer_presets_the_catalog_scope(
    page: Page, server: LiveServer, media_root: Path
) -> None:
    page.goto(f"{server.url}?catalog_folder={media_root}&tag=Farben&match=any")
    expect(page.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    expect(page.get_by_text(f"Katalog: {media_root} · Tags: Farben")).to_be_visible()
    assert "?" not in page.url  # parameters are consumed
