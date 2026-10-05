"""Duplicate viewer in the browser: pick folder, scan, trash duplicates."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from playwright.sync_api import Page, expect

from tests.e2e.conftest import LiveServer, require_frontend
from yamm.apps.duplicate_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.shared.database import DatabaseSettings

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
