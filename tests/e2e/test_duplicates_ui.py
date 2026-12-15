"""Duplicates tab of the thumbnail viewer: scan catalog images, show a group, delete copies."""

import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from playwright.sync_api import Page, expect

from tests.db import run_async
from tests.e2e.conftest import LiveServer, require_frontend
from tests.e2e.test_thumbnail_viewer_ui import _reset_catalog, _set_embeddings
from yamm.apps.darktable_manager.models import DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

pytest.importorskip("numpy")

from tests.fakes import FakeCNN  # noqa: E402


@pytest.fixture
def media_root(tmp_path: Path) -> Path:
    """a1/a2 look alike for the FakeCNN (same first letter), a1 is larger; b1 differs."""
    root = tmp_path / "media"
    (root / "sub").mkdir(parents=True)
    Image.new("RGB", (160, 120), "red").save(root / "a1.png")
    Image.new("RGB", (80, 60), "red").save(root / "sub" / "a2.png")
    Image.new("RGB", (160, 120), "blue").save(root / "b1.png")
    return root


class SlowCNN(FakeCNN):
    def encode_image(self, image_file: Path) -> object:
        time.sleep(1.0)
        return super().encode_image(image_file)


@pytest.fixture
def cnn_factory() -> type[FakeCNN]:
    return FakeCNN


@pytest.fixture
def app(
    cnn_factory: type[FakeCNN],
    page: Page,
    e2e_database: DatabaseSettings,
    live_server: Callable[[FastAPI], LiveServer],
    media_root: Path,
    tmp_path: Path,
) -> Iterator[Page]:
    require_frontend(FRONTEND_DIST)
    files = [media_root / "a1.png", media_root / "sub" / "a2.png", media_root / "b1.png"]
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
        for dt_id, path in enumerate(files, start=1)
    ]
    tags = complete_hierarchy([DtTag(1, "Farben|rot")])
    run_async(_reset_catalog(e2e_database, DarktableData(images, tags, [ImageTag(1, 1)])))
    settings = ThumbnailViewerSettings(
        roots=(tmp_path / "elsewhere",),  # catalog files need not lie below a root
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
        database=e2e_database,
        upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
    )
    server = live_server(create_app(settings, cnn_factory=cnn_factory))  # type: ignore[arg-type]
    page.goto(server.url)
    yield page
    server.stop()  # frees the database for the next server (instance lock)
    run_async(_set_embeddings(e2e_database, dict.fromkeys(files)))
    run_async(_reset_catalog(e2e_database, DarktableData([], [], [])))


def test_scan_show_group_and_delete_duplicates(app: Page, media_root: Path, tmp_path: Path) -> None:
    # the catalog's "check for duplicates" (⚙ menu) presets the scan with the catalog filter
    app.get_by_title("Farben", exact=True).get_by_role("checkbox").check()
    app.get_by_role("button", name="Verwaltung").click()
    app.get_by_role("menuitem", name="⧉ Duplikate prüfen").click()
    expect(app.get_by_role("tab", name="Duplikate")).to_have_attribute("aria-selected", "true")
    chosen = app.get_by_label("Gewählte Bilder")
    expect(chosen).to_have_text("Farben · unbewertet")

    # untick the tag in the scan selection; the filter bar narrows the scan further
    selection = app.get_by_role("navigation", name="Scan-Auswahl")
    selection.get_by_role("checkbox", name="Farben").uncheck()
    expect(chosen).to_have_text("unbewertet")  # the catalog's rating filter came along
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(chosen).to_have_text("Alle Bilder")
    app.get_by_label("Name oder Text enthält").fill("a")
    expect(chosen).to_have_text("Text „a“")
    app.get_by_role("button", name="Scannen").click()
    summary = app.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 2 Bilder verglichen"))
    expect(summary).to_be_visible(timeout=30_000)
    expect(app.get_by_text("Datei: a", exact=False)).to_be_visible()  # the server's scope

    # reset: the whole catalog; a1/a2 are analysed already, only b1 is new
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    expect(chosen).to_have_text("Alle Bilder")
    expect(app.get_by_label("Name oder Text enthält")).to_have_value("")
    app.get_by_role("button", name="Scannen").click()
    dialog = app.get_by_role("alertdialog", name="Bitte bestätigen")
    expect(dialog).to_contain_text("Den ganzen Katalog scannen?")
    dialog.get_by_role("button", name="Abbrechen").click()  # declined: nothing starts
    expect(dialog).to_be_hidden()
    expect(app.get_by_text(re.compile(r"3 Bilder verglichen"))).to_be_hidden()
    app.get_by_role("button", name="Scannen").click()
    app.get_by_role("button", name="Ganzen Katalog scannen").click()
    summary = app.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 3 Bilder verglichen"))
    expect(summary).to_be_visible(timeout=30_000)
    expect(app.get_by_text("(1 neu analysiert)", exact=False)).to_be_visible()
    expect(app.get_by_text("Beste Qualität")).to_have_count(1)
    expect(app.get_by_role("img", name="a1.png")).to_be_visible()  # served by catalog id

    # compare the group side by side; keys rate the active image like in the catalog
    app.get_by_role("button", name="⧉ Vergleichen").click()
    compare = app.get_by_role("dialog", name="Vergleich")
    expect(compare.locator("figure")).to_have_count(2)
    app.keyboard.press("3")
    expect(compare.get_by_label("a1.png").get_by_label("3 von 5 Sternen")).to_be_visible()
    app.keyboard.press("Escape")
    expect(compare).to_have_count(0)
    # marked images too (2 to 4)
    markers = [f"{n} zum Löschen markieren" for n in ("a1.png", "a2.png")]
    for name in markers:
        app.get_by_role("checkbox", name=name).check()
    app.get_by_role("button", name="⧉ Markierte vergleichen").click()
    expect(compare.locator("figure")).to_have_count(2)
    app.keyboard.press("Escape")
    for name in markers:
        app.get_by_role("checkbox", name=name).uncheck()

    # the group opens in the catalog tab, other filters reset
    app.get_by_role("button", name="Im Katalog zeigen →").click()
    expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    expect(app.get_by_role("button", name="Duplikatgruppe (2) ✕")).to_be_visible()
    expect(app.locator("main p").first).to_have_text(re.compile(r"^2 Bilder"))

    # back in the duplicates tab the result is still there; delete the smaller copy
    app.get_by_role("tab", name="Duplikate").click()
    app.get_by_role("button", name="Alle außer bester markieren").click()
    expect(app.get_by_role("checkbox", name="a2.png zum Löschen markieren")).to_be_checked()
    app.get_by_role("button", name=re.compile(r"^1 löschen")).click()
    app.get_by_role("dialog", name="Bilder löschen").get_by_role("button", name="Löschen").click()
    expect(app.get_by_text(re.compile(r"Gelöscht – nach .* verschoben: 1 Bild\."))).to_be_visible()
    expect(app.get_by_text("Keine Duplikate gefunden.")).to_be_visible()
    assert not (media_root / "sub" / "a2.png").exists()
    assert (media_root / "a1.png").exists()
    assert list((tmp_path / "trash").rglob("a2.png"))


def test_scan_compares_several_chosen_folders(app: Page, media_root: Path) -> None:
    app.get_by_role("tab", name="Duplikate").click()
    selection = app.get_by_role("navigation", name="Scan-Auswahl")
    chosen = app.get_by_label("Gewählte Bilder")
    selection.get_by_role("checkbox", name="Unterordner").uncheck()
    # the catalog's folder tree; a click on a name chooses only that folder: a1 and b1 differ
    expect(selection.get_by_role("button", name=f"{media_root.name} aufklappen")).to_be_visible()
    box = selection.get_by_role("checkbox", name=f"{media_root} mitvergleichen")
    box.locator("xpath=following-sibling::button").click()
    expect(selection.get_by_role("button", name=f"{media_root.name} zuklappen")).to_be_visible()
    expect(chosen).to_have_text(f"📁 {media_root.name} (ohne Unterordner)")
    app.get_by_role("button", name="Scannen").click()
    expect(app.get_by_text(re.compile(r"2 Bilder verglichen"))).to_be_visible(timeout=30_000)

    # the ticked sub-folder joins: a2 lies there, its twin a1 in the first folder
    selection.get_by_role("checkbox", name=f"{media_root / 'sub'} mitvergleichen").check()
    expect(chosen).to_have_text(f"📁 {media_root.name} · 📁 sub (ohne Unterordner)")
    expect(selection).to_contain_text("2 gewählt")
    app.get_by_role("button", name="Scannen").click()
    summary = app.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 3 Bilder verglichen"))
    expect(summary).to_be_visible(timeout=30_000)
    expect(app.get_by_text("2 Ordner (ohne Unterordner)", exact=False)).to_be_visible()

    selection.get_by_role("button", name="Alle Ordner").click()
    expect(chosen).to_have_text("Alle Bilder")

    # both lists fold away like in the catalog (remembered)
    folders = selection.get_by_role("list", name="Ordner des Scans")
    selection.get_by_role("button", name="Ordner", exact=True).click()
    expect(folders).to_be_hidden()
    selection.get_by_role("button", name="Tags", exact=True).click()
    expect(selection.get_by_placeholder("Tags filtern …")).to_be_hidden()
    app.reload()
    expect(folders).to_be_hidden()
    selection.get_by_role("button", name="Ordner", exact=True).click()
    selection.get_by_role("button", name="Tags", exact=True).click()
    expect(folders).to_be_visible()
    expect(selection.get_by_placeholder("Tags filtern …")).to_be_visible()


def test_mark_a_group_as_variants(app: Page) -> None:
    app.get_by_role("tab", name="Duplikate").click()
    # a scope of its own: the restored scan of an earlier test must not count as the result
    app.get_by_label("Name oder Text enthält").fill("a")
    expect(app.get_by_label("Gewählte Bilder")).to_have_text("Text „a“")
    app.get_by_role("button", name="Scannen").click()
    summary = app.get_by_text(re.compile(r"1 Gruppen · 2 Dateien · 2 Bilder verglichen"))
    expect(summary).to_be_visible(timeout=30_000)

    # a1/a2 are wanted variants: the group leaves the result, the next scan skips the pair
    app.get_by_role("button", name="≠ Keine Duplikate").click()
    expect(app.get_by_text("2 Bilder als Varianten markiert", exact=False)).to_be_visible()
    expect(app.get_by_text("Keine Duplikate gefunden.")).to_be_visible()
    app.get_by_role("button", name="Scannen").click()
    expect(app.get_by_text("1 Variantenpaare übergangen", exact=False)).to_be_visible(
        timeout=30_000
    )
    expect(app.get_by_text("Keine Duplikate gefunden.")).to_be_visible()


def test_scan_by_file_name(app: Page) -> None:
    app.get_by_role("tab", name="Duplikate").click()
    match = app.get_by_label("Vergleichen nach")
    match.select_option("Dateiname ohne Endung")
    expect(app.get_by_text("Ähnlichkeit")).to_be_hidden()  # no threshold for names
    app.get_by_role("button", name="Scannen").click()
    expect(app.get_by_text("Keine gleichen Dateinamen gefunden.")).to_be_visible(timeout=15_000)
    expect(app.get_by_text(re.compile(r"3 Bilder verglichen in"))).to_be_visible()
    expect(app.get_by_label("Gewählte Bilder")).to_have_text("Alle Bilder")
    app.reload()
    expect(app.get_by_label("Vergleichen nach")).to_have_value("stem")  # remembered


@pytest.mark.parametrize("cnn_factory", [SlowCNN])
def test_scan_shows_progress_and_can_be_cancelled(app: Page) -> None:
    app.get_by_role("tab", name="Duplikate").click()
    app.get_by_role("button", name="Scannen").click()
    app.get_by_role("button", name="Ganzen Katalog scannen").click()
    banner = app.get_by_role("status").filter(has_text="Analysiert")
    expect(banner).to_contain_text(re.compile(r"Analysiert \d / 3 Bilder"), timeout=15_000)
    expect(app.get_by_role("progressbar", name="Analysefortschritt")).to_be_visible()
    expect(banner).to_contain_text("noch", timeout=5_000)  # remaining time once measurable

    banner.get_by_role("button", name="Abbrechen").click()
    expect(app.get_by_text("Scan abgebrochen")).to_be_visible(timeout=10_000)
    expect(app.get_by_role("button", name="Scannen")).to_be_enabled()


@pytest.mark.parametrize("cnn_factory", [SlowCNN])
def test_analyse_missing_images(app: Page) -> None:
    app.get_by_role("tab", name="Duplikate").click()
    expect(app.get_by_text("0 Bilder bereits analysiert")).to_be_visible()
    app.get_by_role("button", name="3 fehlende analysieren").click()
    banner = app.get_by_role("status").filter(has_text="Analyse neuer Katalogbilder")
    expect(banner).to_contain_text(re.compile(r"Analysiert \d / 3 Bilder"), timeout=15_000)
    expect(app.get_by_role("progressbar", name="Fortschritt der Analyse")).to_be_visible()
    expect(app.get_by_role("button", name="Analyse läuft …")).to_be_disabled()
    expect(app.get_by_role("button", name="Scannen")).to_be_enabled()  # the scan stays usable

    banner.get_by_role("button", name="Abbrechen").click()
    expect(app.get_by_text("Analyse abgebrochen")).to_be_visible(timeout=10_000)
    # what was analysed before the cancel stays; the rest is analysed on the next run
    rest = app.get_by_role("button", name=re.compile(r"^[123] fehlende analysieren"))
    expect(rest).to_be_enabled()
    rest.click()
    expect(app.get_by_text("3 Bilder bereits analysiert")).to_be_visible(timeout=15_000)
    expect(app.get_by_role("button", name=re.compile("fehlende analysieren"))).to_have_count(0)
    expect(app.get_by_text("Analyse neuer Katalogbilder")).to_have_count(0)
