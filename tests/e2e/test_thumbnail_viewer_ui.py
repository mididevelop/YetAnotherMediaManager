"""Thumbnail viewer in the browser: tag filter, own tags, folder view."""

import io
import os
import re
import shutil
import time
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from playwright.sync_api import Locator, Page, expect
from sqlalchemy import delete, insert, select, text
from sqlalchemy.exc import DBAPIError

from tests.db import run_async
from tests.e2e.conftest import LiveServer, require_frontend
from tests.e2e.dialogs import answer
from tests.fakes import FakeCaptioner, FakeEncoder, write_fake_upscayl, write_fake_video2x
from tests.gifs import cut_gifs
from tests.raw import make_dng, require_raw
from tests.video import make_video
from yamm.apps.darktable_manager.models import CameraData, DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.duplicate_finder.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.name_tagger.models import CatalogName
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tagging import assign_tags
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.backup import BackupError, BackupOptions, BackupSettings, find_tools
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory

# file -> (darktable id, rating, color)
FILES = {
    "a/beach1.png": (1, 3, "gold"),
    "a/beach2.png": (2, 1, "orange"),
    "b/city.png": (3, 5, "gray"),
}
TAGS = [DtTag(1, "Beach"), DtTag(2, "Caribbean"), DtTag(3, "Places|City")]
CITY_CAMERA = CameraData("SONY", "ILCE-5000", "E 55-210mm", 0.004, 6.3, 100, 145.0)
CATALOG_TABLES = (
    "catalog_renames",
    "catalog_rename_runs",
    "catalog_collections",
    "catalog_collection_images",
    "catalog_removed",
    "catalog_removed_files",
    "catalog_watch_folders",
    "catalog_artists",
    "catalog_name_tags",
    "catalog_names",
    "catalog_name_rules",
    "tag_proposals",
    "image_cluster_members",
    "image_clusters",
    "prompt_suggestions",
    "prompt_images",
    "prompts",
    "prompt_favorites",
    "catalog_image_tags",
    "catalog_tag_closure",
    "catalog_tags",
    "catalog_series",
    "catalog_variants",
    "image_clip_embeddings",
    "catalog_images",
    "upscale_results",
)
#: tooltip of a tag a name in the path gave
NAME_SOURCE = "aus Datei- oder Ordnername"
LINKS = [ImageTag(1, 1), ImageTag(1, 2), ImageTag(2, 1), ImageTag(3, 3)]


def _more_filters(app: Page) -> None:
    """Fold out the rarer filters behind "Filter ▾" (they stay open for the page)."""
    toggle = app.locator("button[aria-expanded]").filter(has_text=re.compile(r"^Filter"))
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()


def _menu(app: Page, name: str) -> None:
    """Open the menu ``name`` of the selection bar ("Bearbeiten", "Ordnen", "Dateien")."""
    bar = app.get_by_role("region", name="Auswahl")
    toggle = bar.locator("button[aria-haspopup]").filter(has_text=re.compile(f"^{name}"))
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()


#: the buttons of the sort order in the filter bar
SORT_BUTTONS = {"taken_desc": "Neueste", "taken": "Älteste", "rating": "★ Beste", "name": "Name"}


def _sort_button(app: Page, order: str) -> Locator:
    """The button of ``order`` in the filter bar's sort order."""
    group = app.get_by_role("group", name="Sortierung")
    return group.get_by_role("button", name=SORT_BUTTONS[order], exact=True)


def _admin(app: Page, entry: str) -> None:
    """Click the entry of the ⚙ menu whose name starts with ``entry``."""
    app.get_by_role("button", name="Verwaltung").click()
    app.get_by_role("menuitem", name=re.compile("^" + re.escape(entry))).click()


def _catalog_data(root: Path) -> DarktableData:
    images = []
    for rel, (dt_id, rating, _) in FILES.items():
        path = root / rel
        images.append(
            DtImage(
                id=dt_id,
                film_id=1,
                filename=path.name,
                version=0,
                source_path=str(path),
                local_path=path,
                width=120,
                height=80,
                taken_at=datetime(2025, 6, dt_id),
                imported_at=None,
                changed_at=None,
                rating=rating,
                rejected=False,
                color_labels=(),
                camera=CITY_CAMERA if rel == "b/city.png" else CameraData(),
            )
        )
    return DarktableData(images, complete_hierarchy(TAGS), LINKS)


#: SQLSTATE of a transaction PostgreSQL aborted to break a deadlock
DEADLOCK_DETECTED = "40P01"


async def _reset_catalog(db: DatabaseSettings, data: DarktableData, attempts: int = 5) -> None:
    """Empty the catalog tables and import ``data`` afresh.

    The live server may still answer a late request of the previous test; its read
    locks and the ``TRUNCATE`` can deadlock. PostgreSQL then aborts one of them, and
    an aborted reset is simply tried again.
    """
    engine = create_engine(db)
    try:
        for attempt in range(1, attempts + 1):
            try:
                async with create_session_factory(engine)() as session, session.begin():
                    await session.execute(text(f"TRUNCATE {', '.join(CATALOG_TABLES)}"))
                    await import_darktable(session, data)
                return
            except DBAPIError as exc:
                if getattr(exc.orig, "sqlstate", None) != DEADLOCK_DETECTED or attempt == attempts:
                    raise
    finally:
        await engine.dispose()


async def _allow_folder_split(db: DatabaseSettings) -> None:
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE catalog_info SET folder_split = true, hotfolder = true")
            )
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def media_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("media")
    for rel, (_, _, color) in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 80), color).save(root / rel)
    return root


@pytest.fixture(scope="module")
def server(
    e2e_database: DatabaseSettings,
    live_server: Callable[[FastAPI], LiveServer],
    media_root: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> LiveServer:
    require_frontend(FRONTEND_DIST)
    tools = tmp_path_factory.mktemp("tools")
    backups = tmp_path_factory.mktemp("backups")
    settings = ThumbnailViewerSettings(
        roots=(media_root,),
        cache_dir=tmp_path_factory.mktemp("thumbs"),
        trash_dir=tmp_path_factory.mktemp("trash"),
        database=e2e_database,
        gifjoin=True,
        # never the real Darktable library (the import below is cancelled anyway)
        darktable=DarktableSettings(
            library=tools / "darktable" / "library-privat.db",
            data=tools / "darktable" / "data.db",
            snapshot_dir=tools / "snapshots",
        ),
        upscaler=UpscalerSettings(
            section={
                "Binary": str(write_fake_upscayl(tools)),
                "Video2xBinary": str(write_fake_video2x(tools)),
            },
            output_dir=tools / "upscaled",
        ),
        # no schedule: backups only on demand, into a temp folder
        backup=BackupSettings(
            defaults=BackupOptions(directory=backups / "default", interval_hours=0),
            state_file=backups / "backup.json",
        ),
    )
    # the catalog splits numbered folders and has a hotfolder (read when the server starts)
    run_async(_allow_folder_split(e2e_database))
    # search texts are encoded by the fake: "red", "green", "blue" (see FakeEncoder)
    # the captioner names the dominant colour of an image (see FakeCaptioner)
    return live_server(
        create_app(settings, encoder_factory=FakeEncoder, captioner_factory=FakeCaptioner)
    )


@pytest.fixture
def app(
    page: Page, server: LiveServer, e2e_database: DatabaseSettings, media_root: Path
) -> Iterator[Page]:
    """Open the viewer on a freshly synced catalog."""
    run_async(_reset_catalog(e2e_database, _catalog_data(media_root)))
    page.goto(server.url)
    # the filter starts at "genau 0 Sterne" (unrated only): the tests start with every image
    page.get_by_label("Vergleich der Sterne").select_option("ge")
    yield page


def _count(page: Page) -> Locator:
    return page.locator("main p").first


def _tag_checkbox(page: Page, path: str) -> Locator:
    return page.get_by_title(path, exact=True).get_by_role("checkbox")


def test_catalog_lists_images_and_filters_by_several_tags(app: Page) -> None:
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    # the catalog's tags are counted over the tag tree
    expect(app.get_by_role("heading", name=re.compile(r"^Tags\s*4$"))).to_be_visible()

    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

    _tag_checkbox(app, "Caribbean").check()  # Beach AND Caribbean
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach1.png")).to_be_visible()

    # a parent tag matches images tagged with its sub-tags
    _tag_checkbox(app, "Beach").uncheck()
    _tag_checkbox(app, "Caribbean").uncheck()
    _tag_checkbox(app, "Places").check()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="city.png")).to_be_visible()


def test_assign_and_remove_own_tag(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    expect(app.get_by_text("2 ausgewählt")).to_be_visible()

    app.get_by_label("Tag hinzufügen").fill("Urlaub|2025")
    app.get_by_role("button", name="Neu anlegen & vergeben").click()
    # the selection is cleared afterwards, a message confirms the tag
    expect(app.get_by_role("status")).to_contain_text("Tag „Urlaub › 2025“ an 2 Bild(er) vergeben.")
    expect(app.get_by_role("region", name="Auswahl")).to_have_count(0)

    remove = app.get_by_role("button", name="Urlaub|2025 entfernen")
    expect(remove).to_have_count(2)
    expect(_tag_checkbox(app, "Urlaub|2025")).to_be_visible()
    expect(app.get_by_title("in YAMM angelegt")).to_have_count(2)  # Urlaub + Urlaub|2025

    app.reload()  # persisted in the database
    expect(remove).to_have_count(2)
    _tag_checkbox(app, "Urlaub").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

    remove.first.click()
    expect(remove).to_have_count(1)
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))  # list refreshes on filter change
    app.reload()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))


def _tag_action(page: Page, path: str, title: str) -> None:
    """Hover the tag row of ``path`` and click its action button starting with ``title``."""
    page.get_by_title(path, exact=True).hover()
    page.get_by_title(re.compile(f"^{re.escape(title)}")).locator("visible=true").click()


def test_tag_synonyms_and_merge(app: Page) -> None:
    _tag_action(app, "Beach", "Synonyme")
    synonyms = app.get_by_label("Beach Synonyme (mit Komma getrennt)")
    synonyms.fill("Strand, beach")
    synonyms.press("Enter")
    expect(app.get_by_title("Synonyme: Strand", exact=True)).to_be_visible()  # own name dropped

    # the quick filter finds a tag by its synonyms
    app.get_by_placeholder("Tags filtern …").fill("stra")
    expect(_tag_checkbox(app, "Beach")).to_be_visible()
    expect(_tag_checkbox(app, "Caribbean")).to_have_count(0)
    app.get_by_placeholder("Tags filtern …").fill("")

    # typing a synonym gives the tag
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_label("Tag hinzufügen").fill("strand")
    app.get_by_role("button", name="„Beach“ vergeben").click()
    expect(app.get_by_role("status")).to_contain_text("an 1 Bild(er) vergeben.")
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    _tag_checkbox(app, "Beach").uncheck()

    # merging: Caribbean's image keeps Beach, Caribbean becomes a synonym
    _tag_action(app, "Caribbean", "In einen anderen Tag")
    into = app.get_by_label("Caribbean zusammenführen in (Tag-Pfad)")
    into.fill("beach")
    into.press("Enter")
    assert "„Caribbean“ in „Beach“ zusammenführen?" in answer(app)
    expect(_tag_checkbox(app, "Caribbean")).to_have_count(0)
    expect(app.get_by_title("Synonyme: Strand, Caribbean", exact=True)).to_be_visible()


def test_select_all_filtered_images_and_tag_them(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    bar = app.get_by_role("region", name="Auswahl")
    bar.get_by_role("button", name="alle 3 gefilterten").click()
    expect(bar.get_by_text("3 ausgewählt")).to_be_visible()
    expect(bar.get_by_role("button", name=re.compile("gefilterten"))).to_have_count(0)

    app.get_by_label("Tag hinzufügen").fill("Alle")
    app.get_by_role("button", name="Neu anlegen & vergeben").click()
    expect(app.get_by_role("status")).to_contain_text("Tag „Alle“ an 3 Bild(er) vergeben.")
    expect(app.get_by_role("button", name="Alle entfernen")).to_have_count(3)


def test_series_stack_cover_and_dissolve(app: Page) -> None:
    for name in ("beach1.png", "beach2.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Strand")
    expect(app.get_by_role("status")).to_contain_text("Serie „Strand“ mit 2 Bildern angelegt.")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))  # one stack and the city

    # open the stack: both images in series order, the first (oldest) is the cover
    app.get_by_role("button", name="Serie Strand mit 2 Bildern öffnen").click()
    expect(app.get_by_role("status", name="Serie")).to_contain_text("Strand")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_title("Titelbild der Serie (zeigt den Stapel)")).to_have_text("★ 1/2")
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    app.get_by_role("button", name="★ Als Titelbild").click()
    expect(app.get_by_text("beach2.png ist jetzt das Titelbild.")).to_be_visible()

    # back: the stack shows the new cover; unstacked every image shows
    app.get_by_role("button", name="← Zurück").click()
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="beach1.png")).to_have_count(0)
    app.get_by_role("button", name="▤ Serien gestapelt").click()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    app.get_by_role("button", name="▤ Serien einzeln").click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

    app.get_by_role("button", name="Serie Strand mit 2 Bildern öffnen").click()
    app.get_by_role("button", name="Serie auflösen").click()
    assert "Die 2 Bilder bleiben im Katalog." in answer(app)
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    expect(app.get_by_role("button", name=re.compile("^Serie .* öffnen$"))).to_have_count(0)


def test_context_menu_arranges_upscales_and_removes_the_selection(app: Page) -> None:
    menu = app.get_by_role("group", name="Aktionen für die Auswahl")

    # a right click outside the selection selects only that image
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("img", name="beach2.png").click(button="right")
    expect(menu).to_contain_text("beach2.png")
    expect(app.get_by_role("checkbox", name="beach1.png auswählen")).not_to_be_checked()
    expect(app.get_by_role("checkbox", name="beach2.png auswählen")).to_be_checked()
    expect(menu.get_by_role("button", name="⤢ Hochskalieren")).to_be_visible()
    app.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    # on the selection it acts on all of it
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("img", name="beach1.png").click(button="right")
    expect(menu).to_contain_text("2 Bilder")
    menu.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Strand")
    expect(app.get_by_role("status")).to_contain_text("Serie „Strand“ mit 2 Bildern angelegt.")
    expect(menu).to_have_count(0)

    # an image joins the series of the stack selected with it
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("img", name="city.png").click(button="right")
    menu.get_by_role("button", name="▤ Zur Serie „Strand“ hinzufügen").click()
    expect(app.get_by_role("status")).to_contain_text("Serie „Strand“ hat jetzt 3 Bilder.")

    # removing from the catalog asks first, as in the selection bar
    app.get_by_role("button", name="▤ Serien gestapelt").click()
    app.get_by_role("img", name="city.png").click(button="right")
    menu.get_by_role("button", name="Aus Katalog entfernen").click()
    answer(app)
    expect(app.get_by_role("status")).to_contain_text("1 Bild(er) aus dem Katalog entfernt")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))


def test_series_overview_opens_and_dissolves(app: Page) -> None:
    for name in ("beach1.png", "beach2.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Strand")

    app.get_by_role("tab", name="Serien").click()
    expect(app.get_by_text("1 Serie", exact=True)).to_be_visible()
    expect(app.get_by_text("2 Bilder · Serie")).to_be_visible()
    app.get_by_placeholder("Name …").fill("zzz")
    expect(app.get_by_text("Keine Serie passt zur Suche.")).to_be_visible()
    app.get_by_placeholder("Name …").fill("stra")

    # a series of two images is flagged and found by the peculiarities filter
    expect(app.get_by_text("nur 2 Bilder", exact=True)).to_be_visible()
    app.get_by_label("Auffälligkeiten").select_option("pair")
    expect(app.get_by_role("button", name="„Strand“ im Katalog öffnen")).to_be_visible()
    app.get_by_label("Auffälligkeiten").select_option("gaps")
    expect(app.get_by_text("Keine Serie passt zur Suche.")).to_be_visible()
    app.get_by_label("Auffälligkeiten").select_option("")
    app.get_by_role("button", name="⚒ Reparieren").click()
    expect(app.get_by_text("Nichts zu reparieren.")).to_be_visible()

    # a click on the cover shows the series' images in the catalog
    app.get_by_role("button", name="„Strand“ im Katalog öffnen").click()
    expect(app.get_by_role("status", name="Serie")).to_contain_text("Strand")
    app.get_by_role("tab", name="Serien").click()

    app.get_by_role("checkbox", name="„Strand“ auswählen").click()
    app.get_by_role("button", name="Auflösen", exact=True).click()
    assert "Die 2 Bilder bleiben im Katalog." in answer(app)
    expect(app.get_by_text("1 Serie aufgelöst.")).to_be_visible()


def test_imported_tags_can_be_removed(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("button", name="Caribbean von der Auswahl entfernen").click()
    expect(app.get_by_role("button", name="Caribbean von der Auswahl entfernen")).to_have_count(0)
    app.reload()
    expect(_tag_checkbox(app, "Caribbean")).to_be_visible()  # the tag itself stays
    _tag_checkbox(app, "Caribbean").check()
    expect(_count(app)).to_have_text(re.compile(r"^0 Bilder"))


def test_folder_view_browses_media_root(app: Page, media_root: Path) -> None:
    app.get_by_role("tab", name="Ordner").click()
    picker = app.get_by_role("navigation", name="Ordner")
    picker.get_by_role("button", name="Aufklappen").first.click()
    picker.get_by_title(str(media_root / "a"), exact=True).click()
    expect(app.get_by_text(re.compile(r"2 Bilder · "))).to_be_visible()
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()


def test_folder_view_shows_exif_on_hover(app: Page, media_root: Path) -> None:
    folder = media_root / "exif"
    folder.mkdir(exist_ok=True)
    exif = Image.Exif()
    exif[0x010F], exif[0x0110] = "Canon", "EOS R5"
    exif.get_ifd(0x8769)[0x8827] = 400  # ISO
    Image.new("RGB", (30, 20)).save(folder / "photo.jpg", exif=exif)
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("img", name="photo.jpg").hover()
        overlay = app.get_by_label("EXIF-Daten")
        expect(overlay).to_contain_text("Canon EOS R5")
        expect(overlay).to_contain_text("ISO 400")
    finally:
        shutil.rmtree(folder)


def test_upscale_switches_the_image_and_restores_it(app: Page, media_root: Path) -> None:
    folder = media_root / "a"
    try:
        app.get_by_role("checkbox", name="beach1.png auswählen").click()
        _menu(app, "Dateien")
        app.get_by_label("Faktor").select_option("2")
        app.get_by_role("button", name="⤢ Hochskalieren").click()
        expect(app.get_by_role("button", name=re.compile("1 fertig"))).to_be_visible()

        # the tile shows the upscaled file next to the original (selection stays)
        expect(app.get_by_role("img", name="beach1_x2.png")).to_be_visible()
        badge = app.get_by_label("beach1_x2.png ist hochskaliert")
        expect(badge).to_have_text("⤢ 2×")
        expect(app.get_by_role("region", name="Auswahl")).to_contain_text("beach1_x2.png")
        assert sorted(p.name for p in folder.iterdir()) == [
            "beach1.png",
            "beach1_x2.png",
            "beach2.png",
        ]

        # the lightbox names the original and restores it
        app.get_by_role("img", name="beach1_x2.png").click()
        lightbox = app.get_by_role("dialog")
        expect(lightbox).to_contain_text("Hochskaliert (2×, upscayl-standard-4x) von beach1.png")
        lightbox.get_by_role("button", name="↶ Original wiederherstellen").click()
        answer(app)
        expect(app.get_by_role("status")).to_contain_text("1 Original wiederhergestellt.")
        app.keyboard.press("Escape")
        expect(app.get_by_role("img", name="beach1.png")).to_be_visible()
        expect(app.get_by_label("beach1.png ist hochskaliert")).to_have_count(0)
        assert not (folder / "beach1_x2.png").exists()  # into the trash folder

        # deleting an upscaled image keeps its original unless asked otherwise
        _menu(app, "Dateien")
        app.get_by_role("button", name="⤢ Hochskalieren").click()
        expect(app.get_by_role("img", name="beach1_x2.png")).to_be_visible()
        app.get_by_role("button", name="🗑 Löschen").click()
        confirm = app.get_by_role("dialog", name="Bilder löschen")
        original = confirm.get_by_role("checkbox", name=re.compile("Original mit löschen"))
        expect(original).not_to_be_checked()
        expect(confirm).to_contain_text("verschoben werden: 1 Bild.")
        original.check()
        expect(confirm).to_contain_text("verschoben werden: 2 Bilder.")
        original.uncheck()
        expect(confirm).to_contain_text("verschoben werden: 1 Bild.")
        confirm.get_by_role("button", name="Löschen").click()
        expect(app.get_by_role("img", name="beach1_x2.png")).to_have_count(0)
        assert sorted(p.name for p in folder.iterdir()) == ["beach1.png", "beach2.png"]
    finally:
        (folder / "beach1_x2.png").unlink(missing_ok=True)  # the media folder is shared


def test_darktable_import_names_its_database(app: Page) -> None:
    # the one-time import is in the ⚙ menu
    app.get_by_role("button", name="Verwaltung").click()
    source = app.get_by_label("Darktable-Datenbank")
    expect(source).to_have_text(re.compile(r"^…/[^/]+/darktable/library-privat.db$"))
    library = source.get_attribute("title")
    assert library is not None and library.endswith("/darktable/library-privat.db")

    app.get_by_role("menuitem", name="⇧ Aus Darktable importieren …").click()
    assert f"Quelle: {library}" in answer(app, accept=False)
    if not app.get_by_role("menuitem", name="⇧ Aus Darktable importieren …").is_visible():
        app.get_by_role("button", name="Verwaltung").click()  # the dialog closed the menu
    expect(app.get_by_role("menuitem", name="⇧ Aus Darktable importieren …")).to_be_enabled()


def test_check_marks_missing_files(app: Page, media_root: Path) -> None:
    beach2 = media_root / "a" / "beach2.png"
    hidden = beach2.with_name("beach2.moved")
    beach2.rename(hidden)
    try:
        _admin(app, "🖼 Prüfen & Vorschaubilder")
        missing = app.get_by_role("button", name="1 Bild fehlt")
        expect(missing).to_be_visible()
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))  # hidden by default
        expect(app.get_by_role("link", name="(Liste)")).to_have_attribute(
            "href", "/api/catalog/missing.txt"
        )

        missing.click()  # switches the filter to "nur fehlende"
        _more_filters(app)
        expect(app.get_by_label("Fehlende Dateien")).to_have_value("only")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_text("Datei fehlt")).to_be_visible()
    finally:
        hidden.rename(beach2)


def test_check_flags_damaged_files(app: Page, media_root: Path) -> None:
    city = media_root / "b" / "city.png"
    intact = city.read_bytes()
    city.write_bytes(b"kaputt")
    try:
        _admin(app, "🖼 Prüfen & Vorschaubilder")
        damaged = app.get_by_role("button", name="1 beschädigt")
        expect(damaged).to_be_visible()
        tile = app.locator("main figure", has_text="city.png")
        expect(tile).to_contain_text("Datei nicht lesbar")

        damaged.click()  # filters the damaged images
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("button", name="⚠ nur beschädigte ✕")).to_be_visible()
        tile.get_by_role("button").first.click()
        expect(app.get_by_role("dialog").get_by_role("alert")).to_contain_text("Datei nicht lesbar")
        app.keyboard.press("Escape")

        # a replaced file loses the mark with the next check
        city.write_bytes(intact)
        _admin(app, "🖼 Prüfen & Vorschaubilder")
        expect(damaged).to_have_count(0)
    finally:
        city.write_bytes(intact)


def test_unreachable_folder_is_named(app: Page, media_root: Path) -> None:
    folder = media_root / "a"
    hidden = media_root / "a.moved"  # like a folder that is not mounted
    folder.rename(hidden)
    try:
        expect(app.get_by_role("alert")).to_have_count(0)
        _admin(app, "🖼 Prüfen & Vorschaubilder")
        expect(app.get_by_role("button", name="2 Bilder fehlen")).to_be_visible()
        alert = app.get_by_role("alert")
        expect(alert).to_contain_text("Ein Ordner ist nicht erreichbar")
        expect(alert).to_contain_text(f"{folder} (2 Bilder)")
        expect(alert).to_contain_text("Ist das Laufwerk verbunden?")  # not in a container
    finally:
        hidden.rename(folder)


def test_remove_all_missing_images(app: Page, media_root: Path) -> None:
    city = media_root / "b" / "city.png"
    kept = city.read_bytes()
    city.unlink()  # deleted outside YAMM
    try:
        _admin(app, "🖼 Prüfen & Vorschaubilder")
        expect(app.get_by_role("button", name="1 Bild fehlt")).to_be_visible()
        app.get_by_role("button", name="(entfernen …)").click()
        message = answer(app)
        assert "1 fehlende Bilder aus dem Katalog entfernen?" in message
        done = app.get_by_role("status").filter(has_text="aus dem Katalog entfernt")
        expect(done).to_be_visible()
        expect(app.get_by_role("button", name="1 Bild fehlt")).to_have_count(0)
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    finally:
        city.write_bytes(kept)


def test_import_folder_rate_label_and_write_xmp(app: Page, media_root: Path) -> None:
    # a folder that never was in Darktable, below the media root
    new = media_root / "neu"
    new.mkdir(exist_ok=True)
    Image.new("RGB", (30, 20), "purple").save(new / "fresh.png")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(new), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("1 neu · 0 schon im Katalog")).to_be_visible()

        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))

        # rate in the lightbox with the keyboard (darktable keys)
        app.get_by_role("img", name="fresh.png").click()
        app.keyboard.press("4")
        expect(app.get_by_role("dialog").get_by_label("4 von 5 Sternen")).to_be_visible()
        app.keyboard.press("Escape")

        # label + export via the selection bar
        app.get_by_role("checkbox", name="fresh.png auswählen").click()
        app.get_by_role("button", name="Lila setzen").click()
        expect(app.get_by_role("button", name="Lila entfernen")).to_be_visible()
        _menu(app, "Dateien")
        bar = app.get_by_role("region", name="Auswahl")
        bar.get_by_role("menuitem", name="XMP-Dateien schreiben").click()
        answer(app)
        expect(bar.get_by_role("button", name=re.compile("^Dateien"))).to_be_visible()
        for _ in range(100):
            if (meta := read_sidecar(new / "fresh.png")) is not None:
                break
            app.wait_for_timeout(100)
        assert meta == XmpMetadata(rating=4, color_labels=(4,))
    finally:
        for file in new.iterdir():
            file.unlink()
        new.rmdir()


def test_videos_get_a_poster_a_filter_and_a_player(app: Page, media_root: Path) -> None:
    clips = media_root / "clips"
    clips.mkdir(exist_ok=True)
    make_video(clips / "clip.webm", seconds=2)  # Chromium plays VP8
    make_video(clips / "clip.wmv", seconds=2)  # no browser does
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(clips), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()
        expect(app.get_by_text("· 1 Videos zum Umwandeln")).to_be_visible()

        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))
        _more_filters(app)
        app.get_by_label("Art der Dateien").select_option("convert")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))
        expect(app.get_by_title(re.compile("^Video – nicht jeder Browser"))).to_have_text("⟳ 0:02")
        app.get_by_label("Art der Dateien").select_option("video")
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
        expect(app.get_by_title("Video – Klick öffnet den Player").first).to_contain_text("0:02")

        app.get_by_role("img", name="clip.webm").click()
        dialog = app.get_by_role("dialog")
        expect(dialog.locator("video")).to_be_visible()
        app.keyboard.press("Escape")

        app.get_by_role("img", name="clip.wmv").click()
        expect(dialog).to_contain_text("Dieses Video kann der Browser nicht abspielen")
        expect(dialog.get_by_role("link", name="⬇ Datei herunterladen")).to_be_visible()
        # the browser is tried first; once it fails the conversion is offered
        expect(dialog.locator("video")).to_have_count(0)
        # on request the video is replaced by an mp4 (Playwright's Chromium has no H.264,
        # so it may reject the file; that it was made and offered is what counts)
        dialog.get_by_role("button", name="▶ In Browser-Format umwandeln").click()
        offered = dialog.locator("video[src*='/file?f=clip.mp4'], :text('Auch die umgewandelte')")
        expect(offered.first).to_be_visible(timeout=30_000)
        app.keyboard.press("Escape")
        expect(app.get_by_role("img", name="clip.mp4")).to_be_visible()
        assert not (clips / "clip.wmv").exists() and (clips / "clip.mp4").is_file()

        app.get_by_label("Art der Dateien").select_option("image")
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    finally:
        for file in clips.iterdir():
            file.unlink()
        clips.rmdir()


def _set_kind(app: Page, server: LiveServer, kind: CatalogKind) -> None:
    """Give the catalog in use another type (the e2e server manages no catalogs) and reload."""
    state = server.app.state.yamm
    state.context.catalog = replace(state.context.catalog, kind=kind)
    app.reload()
    app.get_by_label("Vergleich der Sterne").select_option("ge")


def test_small_videos_are_upscaled_in_a_digital_art_catalog(
    app: Page, server: LiveServer, media_root: Path
) -> None:
    clips = media_root / "small_clips"
    clips.mkdir(exist_ok=True)
    make_video(clips / "tiny.mp4", seconds=0.4, size=(320, 180))
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(clips), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("1 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()

        # a mixed catalog does not offer it (videos may come from a phone)
        app.get_by_role("checkbox", name="tiny.mp4 auswählen").click()
        _menu(app, "Dateien")
        bar = app.get_by_role("region", name="Auswahl")
        expect(bar.get_by_role("button", name=re.compile("hochskalieren"))).to_have_count(0)
        expect(bar.get_by_role("button", name="⤢ Hochskalieren")).to_have_count(0)
        menu = app.get_by_role("group", name="Aktionen für die Auswahl")
        app.get_by_role("img", name="tiny.mp4").click(button="right")
        expect(menu).to_contain_text("tiny.mp4")
        expect(menu.get_by_role("button", name=re.compile("hochskalieren", re.I))).to_have_count(0)
        app.keyboard.press("Escape")

        # the context menu leads to "Dateien", which shows the progress
        _set_kind(app, server, CatalogKind.DIGITAL_ART)
        app.get_by_role("img", name="tiny.mp4").click(button="right")
        menu.get_by_role("button", name="⤢ Videos hochskalieren …").click()
        expect(menu).to_have_count(0)
        button = bar.get_by_role("button", name="⤢ Auf 1280 hochskalieren")
        expect(button).to_have_attribute(
            "title", re.compile(r"tiny\.mp4: 320 × 180 → 1280 × 720 \(KI ×4\)")
        )
        button.click()
        expect(bar.get_by_role("status")).to_have_text("1 hochskaliert", timeout=60_000)
        expect(app.get_by_role("img", name="tiny_x4.mp4")).to_be_visible()
        assert (clips / "tiny_x4.mp4").is_file()

        # the request of the context menu is not repeated by the next selection
        bar.get_by_role("button", name="Auswahl aufheben").first.click()
        app.get_by_role("checkbox", name="tiny_x4.mp4 auswählen").click()
        files = bar.locator("button[aria-haspopup]").filter(has_text=re.compile("^Dateien"))
        expect(files).to_have_attribute("aria-expanded", "false")
    finally:
        _set_kind(app, server, CatalogKind.MIXED)
        shutil.rmtree(clips)


def test_raw_pairs_get_a_badge_a_lightbox_switch_and_a_filter(app: Page, media_root: Path) -> None:
    require_raw()
    shoot = media_root / "shoot"
    shoot.mkdir(exist_ok=True)
    make_dng(shoot / "IMG_1.DNG", preview=(64, 48))
    Image.new("RGB", (64, 48), "green").save(shoot / "IMG_1.JPG")
    make_dng(shoot / "IMG_2.DNG", preview=(64, 48))
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(shoot), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()

        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))
        expect(app.get_by_title(re.compile("^Kamera-RAW mit JPEG: IMG_1.DNG"))).to_have_text(
            "RAW+JPG"
        )
        expect(app.get_by_title(re.compile("^Kamera-RAW: IMG_2.DNG"))).to_have_text("RAW")
        _more_filters(app)
        app.get_by_label("Art der Dateien").select_option("raw")
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

        # the lightbox shows the camera's JPEG first, the RAW preview on request
        app.get_by_role("img", name="IMG_1.DNG").click()
        lightbox = app.get_by_role("dialog")
        views = lightbox.get_by_role("group", name="Ansicht")
        expect(views.get_by_role("button", name="JPEG")).to_have_attribute("aria-pressed", "true")
        shown = lightbox.locator("img[src*='display=true']")
        expect(shown).not_to_have_attribute("src", re.compile("raw=true"))
        views.get_by_role("button", name="RAW-Vorschau").click()
        expect(shown).to_have_attribute("src", re.compile("raw=true"))
        expect(lightbox.get_by_label("Dateien des Paars")).to_contain_text("IMG_1.JPG")

        # detach the JPEG, then join both again
        lightbox.get_by_role("button", name="⇹ Begleitbild lösen").click()
        answer(app)
        expect(app.get_by_role("status")).to_contain_text("1 Begleitbild gelöst.")
        app.keyboard.press("Escape")
        app.get_by_label("Art der Dateien").select_option("all")
        expect(_count(app)).to_have_text(re.compile(r"^6 Bilder"))
        expect(app.get_by_title(re.compile("^Kamera-RAW: IMG_1.DNG"))).to_have_text("RAW")
        app.get_by_role("checkbox", name="IMG_1.DNG auswählen").click()
        app.get_by_role("checkbox", name="IMG_1.JPG auswählen").click()
        _menu(app, "Ordnen")
        app.get_by_role("button", name="⇄ Zu Paar verbinden").click()
        answer(app)
        expect(app.get_by_role("status")).to_contain_text("sind jetzt ein Paar")
        expect(app.get_by_role("img", name="IMG_1.JPG")).to_have_count(0)
        expect(app.get_by_title(re.compile("^Kamera-RAW mit JPEG: IMG_1.DNG"))).to_have_text(
            "RAW+JPG"
        )
    finally:
        shutil.rmtree(shoot)


def test_gif_snippets_are_joined_in_the_proposed_order(app: Page, media_root: Path) -> None:
    folder = media_root / "gifs"
    folder.mkdir(exist_ok=True)
    cut_gifs(folder, [20, 40])
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("3 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^6 Bilder"))

        # selected out of order; one image alone does not offer the join
        for name in ("part2.gif", "part0.gif", "part1.gif"):
            app.get_by_role("checkbox", name=f"{name} auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="⧉ GIFs zusammenführen").click()
        dialog = app.get_by_role("dialog", name="GIFs zusammenführen")
        # Esc closes the dialog only: the grid keys are off, the selection stays
        expect(dialog.get_by_role("list", name="Reihenfolge")).to_be_visible()
        app.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(app.get_by_text("3 ausgewählt")).to_be_visible()
        _menu(app, "Dateien")
        app.get_by_role("button", name="⧉ GIFs zusammenführen").click()
        order = dialog.get_by_role("list", name="Reihenfolge").get_by_role("listitem")
        expect(order).to_have_count(3)
        for index, name in enumerate(("part0.gif", "part1.gif", "part2.gif")):
            expect(order.nth(index)).to_contain_text(name)
        expect(dialog.get_by_text("passt gut")).to_have_count(2)
        # first and last frame of every snippet are shown, large enough to tell them apart
        for which in ("Erstes", "Letztes"):
            frame = dialog.get_by_role("img", name=f"{which} Bild von part1.gif")
            expect(frame).to_be_visible()
            assert frame.evaluate("img => img.decode().then(() => img.naturalWidth)") > 0
            assert frame.bounding_box()["width"] >= 150

        # the order can be changed by hand
        dialog.get_by_role("button", name="part2.gif nach oben").click()
        expect(order.first).to_contain_text("part0.gif")
        expect(order.nth(1)).to_contain_text("part2.gif")
        expect(dialog.get_by_text("von Hand sortiert").first).to_be_visible()
        dialog.get_by_role("button", name="Neu vorschlagen").click()
        expect(order.nth(1)).to_contain_text("part1.gif")

        dialog.get_by_role("button", name="Zusammenführen").click()
        expect(dialog).to_contain_text("Fertig: part0_merged.gif", timeout=20_000)
        dialog.get_by_role("button", name="Schließen").click()
        expect(app.get_by_role("status")).to_contain_text("part0_merged.gif wurde angelegt.")
        expect(_count(app)).to_have_text(re.compile(r"^7 Bilder"))
        with Image.open(folder / "part0_merged.gif") as merged:
            assert merged.n_frames == 60
        assert (folder / "part1.gif").exists()  # the snippets stay
    finally:
        shutil.rmtree(folder)


def test_a_video_is_made_from_selected_images(app: Page, media_root: Path) -> None:
    target = media_root / "a" / "beach1_video.mp4"
    try:
        for name in ("beach2.png", "beach1.png"):
            app.get_by_role("checkbox", name=f"{name} auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        dialog = app.get_by_role("dialog", name="Video aus Bildern")
        result = dialog.get_by_label("Ergebnis")
        expect(result).to_have_text("2 Bilder → 2 Frames · 0,5 s")  # 4 fps by default
        expect(dialog.get_by_role("img", name="Erstes Bild: beach1.png")).to_be_visible()
        dialog.get_by_label("Bilder pro Sekunde").fill("4")
        dialog.get_by_label("Wiederholen").select_option("3")
        expect(result).to_have_text("2 Bilder → 6 Frames · 1,5 s")
        dialog.get_by_label("Ping-Pong").check()  # two images: nothing to go back to
        expect(result).to_have_text("2 Bilder → 6 Frames · 1,5 s")

        dialog.get_by_role("button", name="Video erstellen").click()
        expect(dialog).to_contain_text("Fertig: beach1_video.mp4", timeout=20_000)
        assert target.exists() and not target.with_name("beach1_video.mp4.part").exists()
        dialog.get_by_role("button", name="▶ Ansehen").click()
        expect(app.locator("video")).to_have_count(1)
        app.keyboard.press("Escape")
        dialog.get_by_role("button", name="Schließen").click()
        expect(app.get_by_role("status")).to_contain_text("beach1_video.mp4 wurde angelegt.")
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))

        # the selection stays; the dialog remembers its settings (4 fps, 3×, ping-pong)
        app.get_by_role("checkbox", name="city.png auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        expect(dialog.get_by_label("Bilder pro Sekunde")).to_have_value("4")
        expect(dialog.get_by_label("Ergebnis")).to_have_text("3 Bilder → 12 Frames · 3 s")
        dialog.get_by_role("button", name="Abbrechen").click()
        expect(dialog).to_have_count(0)
    finally:
        target.unlink(missing_ok=True)


def test_the_images_of_a_video_can_be_sorted_by_hand(app: Page, media_root: Path) -> None:
    target = media_root / "b" / "city_video.mp4"
    try:
        for name in ("city.png", "beach2.png", "beach1.png"):
            app.get_by_role("checkbox", name=f"{name} auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        dialog = app.get_by_role("dialog", name="Video aus Bildern")
        expect(dialog.get_by_role("img", name="Erstes Bild: beach1.png")).to_be_visible()
        dialog.get_by_label("Reihenfolge").select_option("manual")
        order = dialog.get_by_role("list", name="Reihenfolge").get_by_role("listitem")
        expect(order).to_have_count(3)
        for index, name in enumerate(("beach1.png", "beach2.png", "city.png")):
            expect(order.nth(index)).to_contain_text(name)  # starts from the order shown
        dialog.get_by_role("button", name="city.png nach oben").click()
        dialog.get_by_role("button", name="city.png nach oben").click()
        expect(order.first).to_contain_text("city.png")
        expect(dialog.get_by_role("img", name="Erstes Bild: city.png")).to_be_visible()
        order.nth(2).drag_to(order.nth(1))  # beach2 before beach1
        for index, name in enumerate(("city.png", "beach2.png", "beach1.png")):
            expect(order.nth(index)).to_contain_text(name)

        dialog.get_by_role("button", name="Video erstellen").click()
        expect(dialog).to_contain_text("Fertig: city_video.mp4", timeout=20_000)
        assert target.exists()
        dialog.get_by_role("button", name="Schließen").click()

        # sorting by hand is not remembered: the next dialog starts by name again
        _menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        expect(dialog.get_by_label("Reihenfolge")).to_have_value("name")
    finally:
        target.unlink(missing_ok=True)


def test_a_series_offers_a_video_of_its_images(app: Page) -> None:
    for name in ("beach1.png", "city.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Gemischt")
    app.get_by_role("tab", name="Serien").click()
    app.get_by_role("button", name="Video aus „Gemischt“").click()
    dialog = app.get_by_role("dialog", name="Video aus Bildern")
    expect(dialog.get_by_role("heading")).to_have_text("Video aus der Serie „Gemischt“")
    result = dialog.get_by_label("Ergebnis")
    expect(result).to_have_text("2 Bilder → 2 Frames · 0,5 s")
    # photos: every image stands for seconds and cross-fades into the next (24 fps)
    dialog.get_by_label("Einheit des Tempos").select_option("seconds")
    dialog.get_by_label("Sekunden pro Bild").fill("2.5")
    expect(dialog.get_by_label("Übergang")).to_have_value("fade")
    expect(result).to_have_text("2 Bilder → 150 Frames · 5 s")
    dialog.get_by_label("Dauer des Überblendens").fill("1.5")
    expect(dialog).to_contain_text("gekürzt auf 1,2 s")
    expect(result).to_have_text("2 Bilder → 150 Frames · 5 s")  # the server took it
    dialog.get_by_label("Übergang").select_option("cut")  # cuts: held at 2 fps
    expect(result).to_have_text("2 Bilder → 10 Frames · 5 s")
    # flowing order: images without image vectors come last, the dialog says so
    dialog.get_by_label("Reihenfolge").select_option("flow")
    expect(dialog).to_contain_text("2 Bilder sind noch nicht analysiert")
    app.keyboard.press("Escape")
    expect(dialog).to_have_count(0)


def test_watch_folder_imports_new_images(app: Page, media_root: Path) -> None:
    folder = media_root / "wach"
    folder.mkdir(exist_ok=True)

    def image(name: str) -> None:
        Image.new("RGB", (30, 20), "orange").save(folder / name)
        os.utime(folder / name, (time.time() - 3600,) * 2)  # settled: not being written

    image("first.png")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="◎ Überwachen").click()
        answer(app)
        expect(app.get_by_role("button", name="◉ Überwacht")).to_be_visible()

        # watching imported the folder; a new image comes in with the next check
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))
        panel = app.get_by_role("region", name="Überwachte Ordner")
        expect(panel).to_contain_text("wach")
        image("second.png")
        panel.get_by_role("button", name="↻ Jetzt prüfen").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))

        panel.get_by_role("button", name=f"{folder} nicht mehr überwachen").click()
        answer(app)
        expect(panel).to_have_count(0)
    finally:
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()


def test_file_manager_renames_creates_and_moves(app: Page, media_root: Path) -> None:
    folder = media_root / "sortieren"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (30, 20), "teal").save(folder / "move-me.png")
    renamed = media_root / "sortiert"
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("1 neu · 0 schon im Katalog")).to_be_visible()

        # rename: the view follows the folder
        app.get_by_role("button", name="✎ Umbenennen").click()
        answer(app, "sortiert")
        main = app.get_by_role("main")
        expect(main.get_by_title(str(renamed), exact=True).first).to_be_visible()
        assert (renamed / "move-me.png").is_file() and not folder.exists()

        # a new folder is shown right away; back to the renamed one
        app.get_by_role("button", name="+ Neuer Ordner").click()
        answer(app, "ziel")
        expect(app.get_by_text("Keine Bilder in diesem Ordner.")).to_be_visible()
        picker.get_by_title(str(renamed), exact=True).click()

        # move the selected image into it
        app.get_by_role("button", name="Alle auswählen").click()
        app.get_by_role("button", name="➜ Bilder verschieben …").click()
        dialog = app.get_by_role("dialog", name="Verschieben")
        tree = dialog.get_by_role("navigation", name="Ziel")
        tree.get_by_title(str(renamed), exact=True).locator("..").get_by_role(
            "button", name="Aufklappen"
        ).click()
        tree.get_by_title(str(renamed / "ziel"), exact=True).click()
        expect(dialog.get_by_text(re.compile(r"Mit: 1 Katalogbild\b"))).to_be_visible()
        dialog.get_by_role("button", name="Verschieben").click()
        expect(app.get_by_text("Keine Bilder in diesem Ordner.")).to_be_visible()
        assert (renamed / "ziel" / "move-me.png").is_file()

        # the catalog image went along
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))
        expect(app.get_by_role("img", name="move-me.png")).to_be_visible()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(renamed, ignore_errors=True)


def test_folder_view_context_menus(app: Page, media_root: Path) -> None:
    folder = media_root / "kontext"
    folder.mkdir(exist_ok=True)
    for name, color in (("k1.png", "olive"), ("k2.png", "navy")):
        Image.new("RGB", (30, 20), color).save(folder / name)
    renamed = media_root / "kontext2"
    folder_menu = app.get_by_role("group", name="Aktionen für den Ordner")
    files_menu = app.get_by_role("group", name="Aktionen für die Auswahl")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()

        # a right click on a folder of the tree opens it and its menu
        picker.get_by_title(str(folder), exact=True).first.click(button="right")
        expect(folder_menu).to_contain_text("kontext")
        expect(folder_menu.get_by_role("button", name="▤ Ordner als Serie")).to_have_count(0)
        folder_menu.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()

        picker.get_by_title(str(folder), exact=True).first.click(button="right")
        folder_menu.get_by_role("button", name="▤ Ordner als Serie").click()
        assert "als Serie „kontext“ zusammenfassen" in answer(app)
        expect(app.get_by_text("1 Serie(n) angelegt.")).to_be_visible()

        # files: a right click outside the selection selects that file alone
        main = app.get_by_role("main")
        main.get_by_role("img", name="k2.png").click(button="right")
        expect(files_menu).to_contain_text("k2.png")
        expect(app.get_by_role("checkbox", name="k2.png auswählen")).to_be_checked()
        files_menu.get_by_role("button", name="⤢ Öffnen").click()
        expect(app.get_by_role("dialog")).to_be_visible()
        app.keyboard.press("Escape")
        main.get_by_role("img", name="k2.png").click(button="right")
        files_menu.get_by_role("button", name="Alle auswählen").click()
        main.get_by_role("img", name="k1.png").click(button="right")
        expect(files_menu).to_contain_text("2 Bilder")
        files_menu.get_by_role("button", name="Auswahl aufheben").click()
        expect(app.get_by_role("checkbox", name="k1.png auswählen")).not_to_be_checked()

        # the free space of the view: the menu of the folder
        main.get_by_title(str(folder), exact=True).first.click(button="right")
        folder_menu.get_by_role("button", name="✎ Umbenennen …").click()
        answer(app, "kontext2")
        expect(main.get_by_title(str(renamed), exact=True).first).to_be_visible()
        assert (renamed / "k1.png").is_file() and not folder.exists()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(renamed, ignore_errors=True)


def test_split_numbered_folders(app: Page, media_root: Path) -> None:
    pile = media_root / "stapel"
    for rel in ("01_x/a.png", "01_x/b.png", "01_x/c.png", "02_x/d.png", "03_x/e.png"):
        (pile / rel).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (30, 20), "olive").save(pile / rel)
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(pile), exact=True).click()
        app.get_by_role("button", name="⇶ Ordner aufteilen …").click()
        dialog = app.get_by_role("dialog", name="Ordner aufteilen")
        dialog.get_by_label("Bilder je Ordner").fill("2")
        dialog.get_by_label("Hotfolder").select_option(label="03_x")
        preview = dialog.get_by_role("table", name="Vorschau")
        expect(preview).to_contain_text("Hotfolder")
        expect(dialog.get_by_text(re.compile(r"^1 Bild wird verschoben"))).to_be_visible()
        dialog.get_by_role("button", name="Aufteilen").click()
        expect(app.get_by_text("Aufgeteilt: 1 Bild verschoben")).to_be_visible()
        assert sorted(p.name for p in (pile / "02_x").iterdir()) == ["c.png", "d.png"]
        assert [p.name for p in (pile / "03_x").iterdir()] == ["e.png"]
    finally:
        shutil.rmtree(pile, ignore_errors=True)


def test_hotfolder_unpacks_a_zip_into_the_numbered_folder(app: Page, media_root: Path) -> None:
    shelf = media_root / "ablage"
    (shelf / "01_x").mkdir(parents=True)
    Image.new("RGB", (30, 20), "navy").save(shelf / "01_x" / "old.png")
    hot = shelf / "hotfolder"
    hot.mkdir()
    with zipfile.ZipFile(hot / "plain.zip", "w") as archive:
        for name in ("z1.png", "z2.png"):
            data = io.BytesIO()
            Image.new("RGB", (30, 20), "teal").save(data, "PNG")
            archive.writestr(name, data.getvalue())
    os.utime(hot / "plain.zip", (time.time() - 3600,) * 2)  # settled
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(shelf), exact=True).locator("..").get_by_role(
            "button", name="Aufklappen"
        ).click()
        picker.get_by_title(str(hot), exact=True).click()
        app.get_by_role("button", name="◎ Überwachen").click()
        answer(app)

        app.get_by_role("tab", name="Katalog").click()
        panel = app.get_by_role("region", name="Überwachte Ordner")
        hot_status = panel.get_by_label("Hotfolder", exact=True)
        expect(hot_status).to_contain_text("zuletzt 1 Archive · 2 Bilder")
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))
        assert sorted(p.name for p in (shelf / "01_x").iterdir()) == ["old.png", "z1.png", "z2.png"]
        assert [p.name for p in (hot / "_importiert").iterdir()] == ["plain.zip"]
        panel.get_by_role("button", name=f"{hot} nicht mehr überwachen").click()
        answer(app)
    finally:
        shutil.rmtree(shelf, ignore_errors=True)


def test_selection_bar_rows_and_export_menu_fit(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("button", name="alle geladenen").click()
    bar = app.get_by_role("region", name="Auswahl")
    expect(bar.get_by_text("3 ausgewählt")).to_be_visible()

    def box(locator: Locator) -> dict[str, float]:
        result = locator.bounding_box()
        assert result is not None
        return result

    # rating, the actions and their menus share the first row, the tag input starts the
    # second one
    count = box(bar.get_by_text("3 ausgewählt"))
    files = bar.locator("button[aria-haspopup]").filter(has_text=re.compile("^Dateien"))
    menu = box(files)
    reject = box(bar.get_by_role("button", name="⊘ ablehnen"))
    tag_input = box(bar.get_by_label("Tag hinzufügen"))
    for item in (menu, reject):
        assert abs(item["y"] + item["height"] / 2 - (count["y"] + count["height"] / 2)) < 8
    assert tag_input["y"] >= menu["y"] + menu["height"]
    expect(bar.get_by_role("button", name="⤢ Hochskalieren")).to_have_count(0)  # menu closed

    # the menus open upwards, inside the viewport
    _menu(app, "Dateien")
    upscale = box(bar.get_by_role("button", name="⤢ Hochskalieren"))
    item = box(bar.get_by_role("menuitem", name="Als JSON herunterladen"))
    viewport = app.viewport_size
    assert viewport is not None
    assert item["y"] + item["height"] <= viewport["height"]
    assert upscale["y"] + upscale["height"] <= menu["y"]
    app.keyboard.press("Escape")
    expect(bar.get_by_role("button", name="⤢ Hochskalieren")).to_have_count(0)


def test_read_prompts_search_and_show_them_in_the_lightbox(app: Page, media_root: Path) -> None:
    text = "a sunny beach with palm trees"
    sidecars = [
        media_root / "a" / "beach1.json",
        media_root / "a" / "beach2.info.json",
        media_root / "a" / "lost.json",
        media_root / "a" / "broken.json",
    ]
    sidecars[0].write_text(f'{{"filename": "beach1.png", "prompt": "{text}", "seed": "42"}}')
    sidecars[1].write_text(f'{{"meta": {{"id": "beach2"}}, "info": {{"prompt": "{text}"}}}}')
    sidecars[2].write_text('{"filename": "lost.png", "prompt": "a lost owl"}')
    sidecars[3].write_text("{not json")
    try:
        # a filter that excludes the beach images must not hide them below
        _tag_checkbox(app, "Places").check()
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))

        app.get_by_role("tab", name="Prompts").click()
        app.get_by_role("button", name="⟳ Prompts einlesen").click()
        expect(app.get_by_text("2 Bilder verknüpft")).to_be_visible()

        # which sidecars have no image and which cannot be read, and why
        app.get_by_role("button", name="1 nicht lesbar").click()
        expect(app.get_by_text("broken.json", exact=False)).to_be_visible()
        expect(app.get_by_text(re.compile(r"^invalid JSON"))).to_be_visible()
        app.get_by_role("button", name="1 ohne Bild").click()
        dialog = app.get_by_role("dialog", name="Prompts ohne Bild")
        expect(dialog).to_contain_text("lost.json")
        expect(dialog).to_contain_text("Kein Bild „lost.*“ im Ordner")
        # a sidecar without image goes into the trash
        dialog.get_by_role("button", name="🗑 1 JSON-Datei ohne Bilddatei löschen").click()
        assert "eine JSON-Datei ohne Bilddatei" in answer(app)
        expect(dialog.get_by_role("status")).to_contain_text("1 JSON-Datei in den Papierkorb")
        expect(dialog).not_to_contain_text("lost.json")
        assert not sidecars[2].exists()
        app.keyboard.press("Escape")
        expect(dialog).to_be_hidden()

        app.get_by_label("Prompts durchsuchen").fill("palms")
        expect(app.get_by_text("1 Prompts")).to_be_visible()
        expect(app.get_by_text("2 JSON-Dateien")).to_be_visible()
        app.get_by_role("button", name="2 Bilder zeigen").click()

        # the catalog shows exactly the images of this prompt text
        expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
        chip = app.get_by_role("button", name=re.compile(r"^Prompt: a sunny beach"))
        expect(chip).to_be_visible()
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
        expect(_tag_checkbox(app, "Places")).not_to_be_checked()

        # back to the prompt list as it was left, then again to the images
        app.get_by_role("button", name="← Zurück zu den Prompts").click()
        expect(app.get_by_label("Prompts durchsuchen")).to_have_value("palms")
        expect(app.get_by_text("1 Prompts")).to_be_visible()
        app.get_by_role("button", name="2 Bilder zeigen").click()
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

        app.get_by_role("img", name="beach1.png").click()
        panel = app.get_by_role("region", name="Prompt")
        expect(panel).to_contain_text(text)
        expect(panel).to_contain_text("Seed 42")
        panel.get_by_role("button", name="☆").click()
        expect(panel.get_by_role("button", name="★")).to_have_attribute("aria-pressed", "true")
        app.keyboard.press("Escape")

        # full-text filter of the catalog; images without a prompt
        chip.click()
        _more_filters(app)
        app.get_by_label("Prompt enthält").fill("palm")
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
        app.get_by_label("Prompt enthält").fill("")
        app.get_by_label("Prompt vorhanden").select_option("no")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="city.png")).to_be_visible()

        app.get_by_role("tab", name="Prompts").click()
        app.get_by_role("button", name="★ nur Favoriten").click()
        expect(app.get_by_text("1 Prompts")).to_be_visible()
    finally:
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)


def test_generator_filters_and_prompt_insights(app: Page, media_root: Path) -> None:
    sidecars = {
        media_root / "a" / "beach1.json": '{"filename": "beach1.png", "prompt": "a sunny beach",'
        ' "model": "sdxl", "sampler": "euler", "cfgScale": 7}',
        media_root / "a" / "beach2.json": '{"filename": "beach2.png", "prompt": "a rainy beach",'
        ' "model": "flux", "cfgScale": 3.5}',
    }
    for sidecar, content in sidecars.items():
        sidecar.write_text(content)
    try:
        app.get_by_role("tab", name="Prompts").click()
        app.get_by_role("button", name="⟳ Prompts einlesen").click()
        expect(app.get_by_text("2 Bilder verknüpft")).to_be_visible()

        # the evaluation: statistics per model; a click shows its images in the catalog
        app.get_by_role("button", name="📊 Auswertung …").click()
        dialog = app.get_by_role("dialog", name="Prompt-Auswertung")
        models = dialog.get_by_role("table", name="Modell")
        expect(models).to_contain_text("sdxl")
        dialog.get_by_role("tab", name="Phrasen").click()
        expect(dialog).to_contain_text("Zu wenige Beispiele")
        dialog.get_by_role("tab", name="Generator").click()
        models.get_by_role("button", name="flux").click()
        expect(dialog).to_be_hidden()
        expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        chip = app.get_by_role("button", name=re.compile(r"🎛 flux"))
        expect(chip).to_be_visible()
        chip.click()

        # the group "Generator" of the filter: model and CFG range
        _more_filters(app)
        group = app.get_by_role("group", name="Generator")
        group.get_by_role("button", name="🎛 Generator").click()
        group.get_by_label("Modell").select_option("sdxl")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach1.png")).to_be_visible()
        group.get_by_label("Modell").select_option("")
        group.get_by_label("CFG bis").fill("4")
        group.get_by_label("CFG bis").press("Enter")
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        # folded, the set range is a chip
        fold = app.locator("button[aria-expanded]").filter(has_text=re.compile(r"^Filter"))
        fold.click()
        expect(app.get_by_role("button", name=re.compile(r"CFG ≤ 4"))).to_be_visible()
    finally:
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)


async def _set_embeddings(db: DatabaseSettings, vectors: dict[Path, list[float] | None]) -> None:
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            paths = [str(p) for p in vectors]
            await session.execute(delete(ImageEmbedding).where(ImageEmbedding.file_path.in_(paths)))
            rows = [
                {"file_path": str(p), "embedding": v, "model_name": "resnet50"}
                for p, v in vectors.items()
                if v is not None
            ]
            if rows:
                await session.execute(insert(ImageEmbedding), rows)
    finally:
        await engine.dispose()


def _unit(x: float, y: float) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[0], v[1] = x, y
    return v


def test_similar_images_and_the_duplicates_tab(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, city = (media_root / rel for rel in FILES)
    # beach2 close to beach1 (distance ≈ 0.04), city not analysed yet
    vectors = {beach1: _unit(1, 0), beach2: _unit(0.96, 0.28), city: None}
    run_async(_set_embeddings(e2e_database, vectors))
    try:
        app.get_by_role("img", name="beach1.png").click()
        app.get_by_role("button", name="≈ Ähnliche Bilder").click()
        expect(app.get_by_role("button", name="≈ Ähnlich zu beach1.png ✕")).to_be_visible()
        expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        expect(app.get_by_text("≈ 96 %")).to_be_visible()

        # a stricter threshold leaves nothing
        app.get_by_label("Mindest-Ähnlichkeit").fill("0.5")
        expect(app.get_by_text("Keine ähnlichen Bilder")).to_be_visible()
        app.get_by_role("button", name="≈ Ähnlich zu beach1.png ✕").click()
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

        # not analysed: hint with a button that presets the scan in the duplicates tab
        app.get_by_role("checkbox", name="city.png auswählen").click()
        app.get_by_role("button", name="≈ Ähnliche", exact=True).click()
        expect(app.get_by_role("status")).to_contain_text("wurde noch nicht analysiert")
        app.get_by_role("button", name="Ordner auf Duplikate scannen →").click()
        expect(app.get_by_role("tab", name="Duplikate")).to_have_attribute("aria-selected", "true")
        expect(app.get_by_label("Gewählte Bilder")).to_have_text(f"📁 {city.parent.name}")
    finally:
        run_async(_set_embeddings(e2e_database, dict.fromkeys(vectors)))


async def _set_clip_embeddings(db: DatabaseSettings, channels: dict[Path, int]) -> None:
    """Give the catalog images of ``channels`` the fake encoder's vector of that colour."""
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            for path, channel in channels.items():
                image_id = await session.scalar(
                    select(CatalogImage.id).where(CatalogImage.path == str(path))
                )
                vector = FakeEncoder().encode_text(FakeEncoder.COLOURS[channel])
                await session.execute(
                    insert(ImageClipEmbedding),
                    [
                        {
                            "image_id": image_id,
                            "embedding": vector,
                            "model_name": FakeEncoder().model_name,
                        }
                    ],
                )
    finally:
        await engine.dispose()


def test_search_by_content_ranks_the_filtered_images(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, city = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 0, beach2: 0, city: 2}))
    app.reload()  # the stats tell the page that texts can be encoded

    content = app.get_by_label("Bildinhalt")
    content.fill("blue")
    expect(app.get_by_role("status")).to_contain_text("Inhalt „blue“")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    tiles = app.locator("main ul > li")
    expect(tiles.first.get_by_role("img", name="city.png")).to_be_visible()  # nearest first
    expect(_sort_button(app, "taken_desc")).to_be_disabled()

    # the other filters still apply
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)

    content.fill("")
    expect(_sort_button(app, "taken_desc")).to_be_enabled()
    expect(app.get_by_role("status")).to_have_count(0)


def test_analyse_from_the_search_by_content_and_search_by_an_image(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, _ = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 2, beach2: 0}))  # city.png not yet
    app.reload()

    app.get_by_label("Bildinhalt").fill("blue")
    banner = app.get_by_role("status").filter(has_text="Inhalt „blue“")
    expect(banner).to_contain_text("2 von 3 Bildern analysiert")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.locator("main ul > li").first.get_by_role("img", name="beach1.png")).to_be_visible()

    # the missing image is analysed in the background, then found too
    app.get_by_role("button", name="1 fehlende analysieren").click()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    expect(banner).not_to_contain_text("analysiert")
    expect(app.get_by_role("button", name=re.compile("fehlende analysieren"))).to_have_count(0)

    # an image as the query: the others ranked by likeness (city.png is grey -> red)
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_role("button", name="◈ Ähnlicher Inhalt").click()
    expect(app.get_by_role("status").filter(has_text="Inhalt ähnlich zu city.png")).to_be_visible()
    expect(app.get_by_label("Bildinhalt")).to_have_value("")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    tiles = app.locator("main ul > li")
    expect(tiles.first.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)
    expect(_sort_button(app, "taken_desc")).to_be_disabled()

    app.get_by_role("button", name="◈ Inhalt wie city.png ✕").click()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    expect(_sort_button(app, "taken_desc")).to_be_enabled()


def test_tag_suggestions_from_similar_images(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, city = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 0, beach2: 0}))
    app.reload()

    # city.png is not analysed yet: nothing to compare
    app.get_by_role("checkbox", name="city.png auswählen").click()
    bar = app.get_by_role("region", name="Auswahl")
    expect(bar).to_contain_text("keine Tag-Vorschläge: nicht analysiert")
    app.get_by_role("button", name="Auswahl aufheben").click()

    # like both beaches: Beach is on both of them, Caribbean only on one
    run_async(_set_clip_embeddings(e2e_database, {city: 0}))
    app.get_by_role("checkbox", name="city.png auswählen").click()
    suggestions = bar.get_by_label("Tag-Vorschläge")
    expect(suggestions.get_by_role("button")).to_have_text(["+ Beach"])
    expect(suggestions.get_by_role("button", name="+ Beach")).to_have_attribute(
        "title", re.compile("100 % der ähnlichen getaggten Bilder")
    )
    suggestions.get_by_role("button", name="+ Beach").click()
    expect(app.get_by_role("status")).to_contain_text("Tag „Beach“ an 1 Bild(er) vergeben.")
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_tag_suggestions_for_each_image_reviewed_and_given(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, city = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 0, beach2: 0, city: 0}))
    app.reload()

    app.get_by_role("checkbox", name="city.png auswählen").click()
    bar = app.get_by_role("region", name="Auswahl")
    bar.get_by_role("button", name="alle geladenen").click()
    _menu(app, "Bearbeiten")
    bar.get_by_role("button", name="◈ Tags vorschlagen").click()
    dialog = app.get_by_role("dialog", name="Tags vorschlagen")
    # city.png is like both beaches: Beach; each beach has one neighbour per other tag only
    tags = dialog.get_by_role("list", name="Vorgeschlagene Tags")
    expect(tags.get_by_role("checkbox")).to_have_count(1)
    expect(tags).to_contain_text("Beach")
    expect(tags).to_contain_text("1 Bild")
    give = dialog.get_by_role("button", name="Tags vergeben")
    expect(give).to_be_disabled()

    # an image left out gets nothing
    tags.get_by_role("checkbox", name="Beach").check()
    tags.get_by_role("button", name=re.compile("^Bilder")).click()
    images = dialog.get_by_label("Bilder für Beach").get_by_role("button")
    expect(images).to_have_count(1)
    images.click()
    expect(images).to_have_attribute("aria-pressed", "false")
    expect(give).to_be_disabled()
    images.click()

    give.click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_text("Tag „Beach“ vergeben (1 Zuweisung).")).to_be_visible()
    app.get_by_role("button", name="Auswahl aufheben").click()
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_describe_images_by_the_image_model(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    _menu(app, "Bearbeiten")
    bar = app.get_by_role("region", name="Auswahl")
    bar.get_by_role("button", name="✎ Beschreiben (KI)").click()
    dialog = app.get_by_role("dialog", name="Bilder beschreiben")
    expect(dialog).to_contain_text("auf Deutsch")
    dialog.get_by_role("button", name="Beschreiben starten").click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_text("Beschreiben fertig: 1 beschrieben.")).to_be_visible()

    # the loaded image shows its new texts
    _menu(app, "Bearbeiten")
    bar.get_by_role("button", name="✎ Felder").click()
    fields = app.get_by_role("dialog", name="Felder bearbeiten")
    expect(fields.get_by_label("Titel")).to_have_value("Rot")
    expect(fields.get_by_label("Beschreibung")).to_have_value("Ein rotes Bild.")
    fields.get_by_role("button", name="Abbrechen").click()

    # the texts stay: a second run skips the image
    _menu(app, "Bearbeiten")
    bar.get_by_role("button", name="✎ Beschreiben (KI)").click()
    dialog.get_by_role("button", name="Beschreiben starten").click()
    expect(app.get_by_text("Beschreiben fertig: 0 beschrieben, 1 übersprungen.")).to_be_visible()


def test_sidebar_and_its_sections_fold_away(app: Page) -> None:
    sidebar = app.locator("aside")
    tags = app.get_by_role("button", name=re.compile(r"^Tags\s*\d*$"))  # with the number of tags
    expect(_tag_checkbox(app, "Beach")).to_be_visible()
    tags.click()
    expect(tags).to_have_attribute("aria-expanded", "false")
    expect(_tag_checkbox(app, "Beach")).to_have_count(0)
    folders = app.get_by_role("region", name="Katalog-Ordner")
    folders.get_by_role("button", name="Katalog-Ordner").click()
    expect(folders.get_by_role("button", name="Alle Ordner")).to_be_hidden()
    collections = app.get_by_role("region", name="Sammlungen")
    collections.get_by_role("button", name="Sammlungen").click()
    expect(collections.get_by_text("Noch keine")).to_have_count(0)

    app.reload()  # remembered per browser
    expect(_tag_checkbox(app, "Beach")).to_have_count(0)
    tags.click()
    expect(_tag_checkbox(app, "Beach")).to_be_visible()

    # the whole sidebar gives its room to the images
    app.get_by_role("button", name="Seitenleiste ausblenden").click()
    expect(sidebar).to_be_hidden()
    app.reload()
    expect(sidebar).to_be_hidden()
    expect(app.get_by_role("tab", name="Katalog")).to_be_visible()  # the tabs are in the header
    app.get_by_role("button", name="Seitenleiste einblenden").click()
    expect(sidebar.get_by_role("region", name="Sammlungen")).to_be_visible()


def test_remove_and_delete_images_with_their_sidecars(
    app: Page, server: LiveServer, media_root: Path
) -> None:
    folder = media_root / "weg"
    folder.mkdir(exist_ok=True)
    for name, color in (("keep.png", "white"), ("gone.png", "black")):
        Image.new("RGB", (30, 20), color).save(folder / name)
    (folder / "gone.json").write_text('{"filename": "gone.png", "prompt": "a dark night"}')
    (folder / "gone.png.xmp").write_text("<x:xmpmeta xmlns:x='adobe:ns:meta/'/>")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))

        # the confirmation names exactly the files that will move
        app.get_by_role("checkbox", name="gone.png auswählen").click()
        app.get_by_role("button", name="🗑 Löschen").click()
        confirm = app.get_by_role("dialog", name="Bilder löschen")
        expect(confirm).to_contain_text("1 Bild löschen?")
        expect(confirm).to_contain_text(
            "verschoben werden: 1 Bild, 1 Prompt-Datei (JSON) und 1 XMP-Datei."
        )
        expect(confirm.get_by_text("Original mit löschen")).to_have_count(0)  # not upscaled
        confirm.get_by_role("button", name="Löschen").click()
        expect(app.get_by_role("status")).to_contain_text(
            "verschoben: 1 Bild, 1 Prompt-Datei (JSON) und 1 XMP-Datei."
        )
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))
        assert sorted(p.name for p in folder.iterdir()) == ["keep.png"]

        app.get_by_role("checkbox", name="keep.png auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="Aus Katalog entfernen").click()
        answer(app)
        expect(app.get_by_role("status")).to_contain_text("1 Bild(er) aus dem Katalog entfernt")
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
        app.reload()
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
        assert (folder / "keep.png").is_file()
    finally:
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()


def test_date_range_filter(app: Page) -> None:
    # catalog images were taken on 2025-06-01, -02 and -03
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    _more_filters(app)
    app.get_by_label("Datum von").fill("2025-06-02")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_label("Datum bis").fill("2025-06-02")  # both days included
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_title(re.compile(r"^Aufnahmedatum \(Darktable\)"))).to_have_count(1)
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    # reset returns to the start filter "genau 0 Sterne": every image is rated
    expect(_count(app)).to_have_text(re.compile(r"^0 Bilder"))
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_folder_names_images_the_filter_hides(app: Page, media_root: Path) -> None:
    # folder a: beach1 (3 stars) and beach2 (1 star)
    folders = app.get_by_role("region", name="Katalog-Ordner")
    folders.get_by_title(str(media_root / "a"), exact=True).click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_text(re.compile("durch den Filter ausgeblendet"))).to_be_hidden()

    # the start filter "genau 0 Sterne" hides both rated images of the folder
    app.get_by_label("Vergleich der Sterne").select_option("eq")
    expect(_count(app)).to_have_text(re.compile(r"^0 Bilder"))
    expect(_count(app)).to_contain_text("2 von 2 im Ordner durch den Filter ausgeblendet")
    app.get_by_role("button", name="alle zeigen").click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_text(re.compile("durch den Filter ausgeblendet"))).to_be_hidden()
    expect(app.get_by_label("Vergleich der Sterne")).to_have_value("ge")


def test_catalog_folders_quick_filter(app: Page, media_root: Path) -> None:
    folders = app.get_by_role("region", name="Katalog-Ordner")
    filter_box = folders.get_by_placeholder("Ordner filtern …")
    expect(folders.get_by_title(str(media_root / "a"), exact=True)).to_be_visible()
    filter_box.fill("B")  # case does not matter
    expect(folders.get_by_title(str(media_root / "b"), exact=True)).to_be_visible()
    expect(folders.get_by_title(str(media_root / "a"), exact=True)).to_have_count(0)
    filter_box.fill("zzz")
    expect(folders.get_by_text("Kein Ordner passt zu „zzz“.")).to_be_visible()
    filter_box.press("Escape")
    expect(folders.get_by_title(str(media_root / "a"), exact=True)).to_be_visible()


def test_folder_view_makes_a_folder_a_series(app: Page, media_root: Path) -> None:
    app.get_by_role("tab", name="Ordner").click()
    picker = app.get_by_role("navigation", name="Ordner")
    picker.get_by_role("button", name="Aufklappen").first.click()
    picker.get_by_title(str(media_root / "a"), exact=True).click()
    app.get_by_role("button", name="Ordner als Serie").click()
    assert "als Serie „a“ zusammenfassen" in answer(app)
    expect(app.get_by_text("1 Serie(n) angelegt.")).to_be_visible()

    app.get_by_role("tab", name="Serien").click()
    expect(app.get_by_role("button", name="„a“ im Katalog öffnen")).to_be_visible()
    expect(app.get_by_text("2 Bilder · Serie")).to_be_visible()


def test_catalog_view_deletes_a_folder_with_everything_in_it(app: Page, media_root: Path) -> None:
    folder = media_root / "alt"
    (folder / "sub").mkdir(parents=True)
    for name, color in (("one.png", "red"), ("two.png", "blue")):
        Image.new("RGB", (30, 20), color).save(folder / name)
    (folder / "sub" / "notes.txt").write_text("not an image")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))

        folders = app.get_by_role("region", name="Katalog-Ordner")
        folders.get_by_title(str(folder), exact=True).click()
        expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
        note = app.get_by_role("status", name="Ordner")

        # the folder menu on the catalog page: a series named after the folder ...
        menu = app.get_by_role("button", name="📁 alt ▾")
        menu.click()
        app.get_by_role("menuitem", name=re.compile("Ordner als Serie")).click()
        assert "als Serie „alt“ zusammenfassen" in answer(app)
        expect(note).to_contain_text("1 Serie(n) angelegt.")

        # ... and deleting it with everything in it
        menu.click()
        app.get_by_role("menuitem", name=re.compile("Ordner löschen")).click()
        message = answer(app)
        assert "2 Katalogbilder (verlassen den Katalog), 3 Dateien" in message
        assert "1 Unterordner" in message
        expect(note).to_contain_text("Gelöscht: alt · 2 Katalogbilder")
        expect(folders.get_by_title(str(folder), exact=True)).to_have_count(0)
        expect(app.get_by_role("button", name="📁 alt ▾")).to_have_count(0)
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
        assert not folder.exists()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_catalog_view_removes_a_folder_from_the_catalog(app: Page, media_root: Path) -> None:
    folder = media_root / "weg"
    (folder / "sub").mkdir(parents=True)
    for image, color in ((folder / "one.png", "red"), (folder / "sub" / "two.png", "blue")):
        Image.new("RGB", (30, 20), color).save(image)
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("2 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()
        expect(_count(app)).to_have_text(re.compile(r"^5 Bilder"))

        folders = app.get_by_role("region", name="Katalog-Ordner")
        folders.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="📁 weg ▾").click()
        app.get_by_role("menuitem", name=re.compile("Ordner aus Katalog entfernen")).click()
        assert "2 Katalogbilder (mit Unterordnern) aus dem Katalog entfernen?" in answer(app)
        note = app.get_by_role("status", name="Ordner")
        expect(note).to_contain_text("Aus dem Katalog entfernt: weg · 2 Katalogbilder")
        expect(app.get_by_role("button", name="📁 weg ▾")).to_have_count(0)
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
        assert (folder / "one.png").is_file() and (folder / "sub" / "two.png").is_file()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_about_dialog_names_versions_and_models(app: Page) -> None:
    app.get_by_role("button", name="Über YAMM").click()
    dialog = app.get_by_role("dialog", name="Über YAMM")
    expect(dialog.get_by_role("region", name="Programm")).to_contain_text("Python")
    expect(dialog.get_by_role("region", name="Datenbank")).to_contain_text("PostgreSQL")
    models = dialog.get_by_role("region", name="KI-Modelle")
    expect(models).to_contain_text("Qwen/Qwen3-VL-2B-Instruct")
    expect(models).to_contain_text("google/siglip2-base-patch16-224")
    expect(dialog.get_by_role("region", name="Bibliotheken")).to_contain_text("fastapi")
    dialog.get_by_role("button", name="Schließen").click()
    expect(dialog).to_be_hidden()


def test_save_apply_rename_and_delete_collections(app: Page) -> None:
    panel = app.get_by_role("region", name="Sammlungen")
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(app, "Strände")
    saved = panel.get_by_role("button", name="Strände", exact=True)
    expect(saved).to_have_class(re.compile("bg-sky-600"))  # matches the current filter

    # another filter is remembered under "Zuletzt verwendet" once it stays a moment
    _tag_checkbox(app, "Beach").uncheck()
    _tag_checkbox(app, "Places").check()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.wait_for_timeout(1800)
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    # reset returns to the start filter "genau 0 Sterne": every image is rated
    expect(_count(app)).to_have_text(re.compile(r"^0 Bilder"))
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    saved.click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(_tag_checkbox(app, "Beach")).to_be_checked()

    panel.get_by_text("Zuletzt verwendet (1)").click()
    panel.get_by_role("list", name="Zuletzt verwendet").get_by_role("button", name="Places").click()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))

    app.reload()  # saved in the database, recent ones in the browser
    panel.get_by_role("button", name="Strände umbenennen").click()
    answer(app, "Meer")
    expect(panel.get_by_role("button", name="Meer", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Meer löschen").click()
    answer(app)
    expect(panel.get_by_text("Noch keine")).to_be_visible()
    # never kept long enough, the Beach filter is not among the recent ones
    expect(panel.get_by_text("Zuletzt verwendet (1)")).to_be_visible()


def test_finer_filters_rating_rejected_colors_and_file_name(app: Page) -> None:
    # ratings: beach1 3, beach2 1, city 5
    app.get_by_label("Name oder Text enthält").fill("CITY")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.get_by_label("Name oder Text enthält").fill("")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    rating = app.get_by_role("group", name="Bewertung")
    rating.get_by_label("Vergleich der Sterne").select_option("eq")
    rating.get_by_title("3 Sterne").click()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    rating.get_by_label("Vergleich der Sterne").select_option("le")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    rating.get_by_label("Vergleich der Sterne").select_option("eq")
    rating.get_by_title("Sterne zurücksetzen").click()
    expect(rating.get_by_text("unbewertet")).to_be_visible()
    expect(_count(app)).to_have_text(re.compile(r"^0 Bilder"))  # also the start filter
    rating.get_by_label("Vergleich der Sterne").select_option("ge")

    # reject city in the full-size view, then show only rejected images
    app.get_by_role("img", name="city.png").click()
    app.keyboard.press("r")
    expect(app.get_by_role("dialog")).to_contain_text("⊘ abgelehnt")
    app.keyboard.press("Escape")
    _more_filters(app)
    app.get_by_label("Abgelehnte Bilder").select_option("only")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="city.png")).to_be_visible()
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    app.get_by_label("Vergleich der Sterne").select_option("ge")

    # color labels: beach1 red + green, beach2 red
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("button", name="Rot setzen").click()
    app.get_by_role("button", name="Grün setzen").click()
    expect(app.get_by_role("button", name="Grün entfernen")).to_be_visible()
    app.get_by_role("button", name="Auswahl aufheben").click()
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    app.get_by_role("button", name="Rot setzen").click()
    expect(app.get_by_role("button", name="Rot entfernen")).to_be_visible()
    app.get_by_role("button", name="Auswahl aufheben").click()

    colors = app.get_by_role("group", name="Farblabels")
    colors.get_by_role("button", name="Rot", exact=True).click()
    colors.get_by_role("button", name="Grün", exact=True).click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))  # any of them
    colors.get_by_role("button", name="Farben verknüpfen").click()
    expect(colors.get_by_role("button", name="Farben verknüpfen")).to_have_text("UND")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach1.png")).to_be_visible()


def test_lighttable_keys_and_compare_view(app: Page) -> None:
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    app.mouse.move(5, 5)  # the cursor follows the mouse: keep it off the tiles
    current = app.locator("figure[aria-current='true']")

    # newest first: city, beach2, beach1; rating keys act on the image under the cursor
    app.keyboard.press("ArrowRight")
    expect(current).to_contain_text("city.png")
    app.keyboard.press("4")
    expect(current.get_by_label("4 von 5 Sternen")).to_be_visible()

    # Space selects, Shift+arrow extends; keys then act on the selection
    app.keyboard.press("ArrowRight")
    app.keyboard.press("Space")
    expect(app.get_by_role("region", name="Auswahl")).to_contain_text("beach2.png")
    app.keyboard.press("Shift+ArrowRight")
    expect(app.get_by_text("2 ausgewählt")).to_be_visible()
    expect(current).to_contain_text("beach1.png")
    app.keyboard.press("F1")
    expect(app.get_by_role("button", name="Rot entfernen")).to_be_visible()  # both red

    # compare the two side by side; the active one gets the keys
    app.get_by_role("button", name="⧉ Vergleichen").click()
    compare = app.get_by_role("dialog", name="Vergleich")
    expect(compare.locator("figure")).to_have_count(2)
    app.keyboard.press("2")
    expect(compare.get_by_label("beach2.png").get_by_label("2 von 5 Sternen")).to_be_visible()
    app.keyboard.press("ArrowRight")
    app.keyboard.press("r")
    expect(compare.get_by_label("beach1.png")).to_contain_text("⊘ abgelehnt")
    app.keyboard.press("Escape")
    expect(compare).to_have_count(0)

    app.keyboard.press("Escape")
    expect(app.get_by_text("2 ausgewählt")).to_have_count(0)
    app.keyboard.press("Control+a")
    expect(app.get_by_text("3 ausgewählt")).to_be_visible()
    app.keyboard.press("Escape")
    # up/down jump a whole row (all three tiles share one row here)
    app.keyboard.press("ArrowUp")
    expect(current).to_contain_text("city.png")
    app.keyboard.press("ArrowDown")
    expect(current).to_contain_text("beach1.png")
    app.keyboard.press("Enter")  # opens the image under the cursor
    expect(app.get_by_role("dialog")).to_contain_text("beach1.png")
    app.keyboard.press("Escape")

    # a tile opened by click keeps the focus: Enter must still open the cursor's image
    app.get_by_role("img", name="city.png").click()
    expect(app.get_by_role("dialog")).to_contain_text("city.png")
    app.keyboard.press("Escape")
    app.mouse.move(5, 5)
    app.keyboard.press("ArrowRight")
    expect(current).to_contain_text("beach2.png")
    app.keyboard.press("Enter")
    expect(app.get_by_role("dialog")).to_contain_text("beach2.png")


def test_copy_and_paste_metadata(app: Page) -> None:
    def tile(name: str) -> Locator:
        return app.locator("main figure", has_text=name)

    # beach1: 3 stars, tags Beach + Caribbean; city: 5 stars, tag City
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="Kopieren", exact=True).click()
    expect(app.get_by_role("status")).to_contain_text(
        "Metadaten von beach1.png kopiert: ★3 · keine Farbe · 2 Tags"
    )
    app.get_by_role("button", name="Auswahl aufheben").click()

    app.get_by_role("checkbox", name="city.png auswählen").click()
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="Einfügen ▾").click()
    paste = app.get_by_role("dialog", name="Metadaten einfügen")
    paste.get_by_role("button", name="Auf Auswahl einfügen (Strg+V)").click()
    expect(app.get_by_role("status")).to_contain_text("auf 1 Bild(er) übertragen")
    expect(tile("city.png").get_by_label("3 von 5 Sternen")).to_be_visible()
    expect(tile("city.png")).to_contain_text("Caribbean")
    expect(tile("city.png")).to_contain_text("City")  # appended

    # replace: tags become exactly the copied ones, the rating is left out
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="Einfügen ▾").click()
    paste.get_by_label("Bewertung").uncheck()
    paste.get_by_label("ersetzen").check()
    paste.get_by_role("button", name="Auf Auswahl einfügen (Strg+V)").click()
    expect(tile("city.png").get_by_role("button", name="City entfernen")).to_have_count(0)
    expect(tile("city.png")).to_contain_text("Beach")

    # keyboard: copy the image under the cursor, paste onto the next one
    app.keyboard.press("Escape")
    app.mouse.move(5, 5)
    for _ in range(3):  # the cursor followed the mouse: move it to the first image
        app.keyboard.press("ArrowLeft")
    expect(app.locator("figure[aria-current='true']")).to_contain_text("city.png")
    app.keyboard.press("Control+c")
    expect(app.get_by_role("status")).to_contain_text("Metadaten von city.png kopiert")
    app.keyboard.press("ArrowRight")  # beach2: tag Beach only
    app.keyboard.press("Control+v")
    expect(tile("beach2.png")).to_contain_text("Caribbean")


def test_undo_paste_and_history(app: Page) -> None:
    def tile(name: str) -> Locator:
        return app.locator("main figure", has_text=name)

    # beach1: 3 stars, tags Beach + Caribbean; city: 5 stars, tag City
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="Kopieren", exact=True).click()
    app.get_by_role("button", name="Auswahl aufheben").click()
    app.get_by_role("checkbox", name="city.png auswählen").click()
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="Einfügen ▾").click()
    paste = app.get_by_role("dialog", name="Metadaten einfügen")
    paste.get_by_role("button", name="Auf Auswahl einfügen (Strg+V)").click()
    expect(tile("city.png").get_by_label("3 von 5 Sternen")).to_be_visible()

    # the notice offers to take it back
    app.get_by_role("status").get_by_role("button", name="↶ Rückgängig").click()
    expect(app.get_by_role("status")).to_contain_text("Rückgängig: 1 Bild zurückgesetzt.")
    expect(tile("city.png").get_by_label("5 von 5 Sternen")).to_be_visible()
    expect(tile("city.png")).not_to_contain_text("Caribbean")

    # Strg+Z: this window has nothing left to take back
    app.keyboard.press("Escape")
    app.keyboard.press("Control+z")
    expect(app.get_by_role("status")).to_contain_text("Nichts mehr zurückzunehmen")

    # the history lists the entry as taken back
    _admin(app, "↶ Verlauf …")
    history = app.get_by_role("dialog", name="Verlauf")
    newest = history.get_by_role("list", name="Änderungen").get_by_role("listitem").first
    expect(newest).to_contain_text("Eingefügt")
    expect(newest).to_contain_text("zurückgenommen")
    expect(newest.get_by_role("button", name="↶ Rückgängig")).to_have_count(0)


def test_camera_data_and_descriptive_fields(app: Page) -> None:
    _more_filters(app)
    app.get_by_role("group", name="Aufnahme").get_by_role("button", name="📷 Aufnahme").click()
    app.get_by_label("Kamera").select_option("ILCE-5000")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.get_by_label("Kamera").select_option("")

    app.get_by_role("img", name="city.png").click()
    lightbox = app.get_by_role("dialog").first
    expect(lightbox.get_by_label("Aufnahmedaten")).to_have_text(
        "SONY ILCE-5000 · E 55-210mm · 1/250 s · f/6.3 · ISO 100 · 145 mm"
    )
    lightbox.get_by_role("button", name="✎ Felder bearbeiten").click()
    fields = app.get_by_role("dialog", name="Felder bearbeiten")
    fields.get_by_label("Titel").fill("Skyline")
    fields.get_by_label("Urheber").fill("Midi")
    fields.get_by_role("button", name="Speichern").click()
    expect(fields).to_have_count(0)
    expect(lightbox).to_contain_text("Skyline")
    expect(lightbox).to_contain_text("Urheber: Midi")
    app.keyboard.press("Escape")

    # several images at once: differing fields stay untouched
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("checkbox", name="city.png auswählen").click()
    _menu(app, "Bearbeiten")
    app.get_by_role("button", name="✎ Felder", exact=True).click()
    expect(fields.get_by_label("Titel")).to_have_attribute(
        "placeholder", re.compile("unterschiedlich")
    )
    fields.get_by_label("Rechte").fill("© Midi")
    fields.get_by_role("button", name="Speichern").click()
    expect(fields).to_have_count(0)
    app.get_by_role("button", name="Auswahl aufheben").click()

    app.get_by_label("Name oder Text enthält").fill("© midi")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_label("Name oder Text enthält").fill("skyline")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))


def test_status_dialog_lists_the_checks(app: Page) -> None:
    app.get_by_role("button", name="Verwaltung").click()
    app.get_by_role("menuitem", name=re.compile("^🩺 Status")).click()
    dialog = app.get_by_role("dialog", name="Status")
    rows = dialog.get_by_role("listitem")
    expect(rows).to_have_count(13)  # with "RAW-Dateien" (mixed catalog)
    database = rows.filter(has_text="Datenbank").first
    expect(database).to_have_attribute("data-level", "ok")
    size = rows.filter(has_text="Datenbank-Größe")
    expect(size).to_contain_text("Dieser Katalog")
    size.get_by_role("button", name="Details").click()
    tables = size.get_by_role("table", name="Tabellen dieses Katalogs")
    expect(tables.get_by_role("row").filter(has_text="catalog_images")).to_have_count(1)
    size.get_by_role("button", name="Details").click()
    expect(tables).to_have_count(0)
    agent = rows.filter(has_text="Upscale-Agent")
    expect(agent).to_have_attribute("data-level", "off")
    expect(agent).to_contain_text("Nicht eingerichtet")
    dialog.get_by_role("button", name="Neu prüfen").click()
    expect(dialog.get_by_role("button", name="Neu prüfen")).to_be_enabled()
    app.keyboard.press("Escape")
    expect(dialog).to_have_count(0)


def test_job_overview_from_the_header_the_status_page_and_the_address(
    app: Page, server: LiveServer, media_root: Path
) -> None:
    folder = media_root / "jobs"
    folder.mkdir(exist_ok=True)
    Image.new("RGB", (8, 8), "red").save(folder / "job.png")
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("1 neu · 0 schon im Katalog")).to_be_visible()

        app.get_by_role("button", name=re.compile("^Hintergrundjobs")).click()
        dialog = app.get_by_role("dialog", name="Hintergrundjobs")
        finished = dialog.get_by_role("region", name="Beendete Jobs")
        folder_import = finished.get_by_role("listitem").filter(has_text="Ordner-Import").first
        folder_import.get_by_role("button", name=re.compile("Details: 1 geprüft")).click()
        expect(folder_import.get_by_text(str(folder))).to_be_visible()
        app.keyboard.press("Escape")
        expect(dialog).to_have_count(0)

        app.get_by_role("button", name="Verwaltung").click()
        app.get_by_role("menuitem", name=re.compile("^🩺 Status")).click()
        app.get_by_role("dialog", name="Status").get_by_role("link", name="Details …").click()
        expect(app.get_by_role("dialog", name="Status")).to_have_count(0)
        expect(dialog).to_be_visible()
        app.keyboard.press("Escape")

        app.goto(f"{server.url}#jobs")
        expect(app.get_by_role("dialog", name="Hintergrundjobs")).to_be_visible()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_backup_dialog_chooses_folder_and_backs_up(app: Page, tmp_path: Path) -> None:
    try:
        find_tools(BackupSettings())
    except BackupError as exc:
        pytest.skip(f"no pg_dump: {exc}")
    target = tmp_path / "Sicherung"
    target.mkdir()
    menu = app.get_by_role("button", name="Verwaltung")
    expect(menu.locator("span")).to_have_class(re.compile("bg-amber"))  # no backup yet
    menu.click()
    entry = app.get_by_role("menuitem", name=re.compile("^💾 Datenbank-Sicherung"))
    expect(entry).to_contain_text("Keine Sicherung")
    entry.click()
    dialog = app.get_by_role("dialog", name="Datenbank-Sicherung")

    # choose the folder in the server's file system
    dialog.get_by_label("Zielordner").fill(str(tmp_path))
    dialog.get_by_role("button", name="Durchsuchen …").click()
    browser = dialog.get_by_label("Ordnerauswahl")
    browser.get_by_role("button", name="📁 Sicherung").click()
    expect(browser.get_by_text(str(target), exact=True)).to_be_visible()
    browser.get_by_role("button", name="Diesen Ordner wählen").click()
    expect(dialog.get_by_label("Zielordner")).to_have_value(str(target))
    dialog.get_by_label("Automatisch").select_option("täglich")
    expect(dialog.get_by_role("button", name="Jetzt sichern")).to_be_disabled()  # save first
    dialog.get_by_role("button", name="Speichern").click()

    dialog.get_by_role("button", name="Jetzt sichern").click()
    expect(dialog.get_by_text("Vorhandene Sicherungen (1)")).to_be_visible(timeout=20_000)
    expect(menu.locator("span")).to_have_count(0)  # the badge is gone
    (archive,) = target.glob("yamm_e2e-*.dump")
    assert archive.stat().st_size > 0

    # a new backup was read back; a test restore into a scratch database proves it
    expect(dialog.get_by_label("Prüfstand")).to_have_text("✓")
    dialog.get_by_role("button", name="Prüfen", exact=True).click()
    expect(dialog.get_by_text("lässt sich einspielen")).to_be_visible(timeout=60_000)
    expect(dialog.get_by_label("Prüfstand")).to_have_text("✓✓")

    # the choice is kept by the server
    app.reload()
    app.get_by_role("button", name="Verwaltung").click()
    expect(entry).to_contain_text("Gesichert vor 0 min")
    entry.click()
    dialog = app.get_by_role("dialog", name="Datenbank-Sicherung")
    expect(dialog.get_by_label("Zielordner")).to_have_value(str(target))
    expect(dialog.get_by_label("Automatisch")).to_have_value("24")


def _slideshow(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Diashow")


def _start_filter_slideshow(page: Page) -> Locator:
    """Start the show of the toolbar (the whole filter) and return its player."""
    page.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
    show = _slideshow(page)
    expect(show.get_by_role("img")).to_be_visible()
    return show


def test_slideshow_over_the_filter_and_the_selection(app: Page) -> None:
    # city is rejected, and the filter shows rejected images: no show plays it
    app.get_by_role("img", name="city.png").click()
    app.keyboard.press("r")
    expect(app.get_by_role("dialog")).to_contain_text("⊘ abgelehnt")
    app.keyboard.press("Escape")
    _more_filters(app)
    app.get_by_label("Abgelehnte Bilder").select_option("show")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    show = _start_filter_slideshow(app)
    position = show.get_by_label("Position")
    expect(position).to_have_text("1 / 2")
    app.keyboard.press(" ")  # pause: only the keys move on
    expect(show).to_have_attribute("data-paused", "true")
    first = show.get_by_role("img").get_attribute("alt")
    app.keyboard.press("ArrowRight")
    expect(position).to_have_text("2 / 2")
    expect(show.get_by_role("img")).not_to_have_attribute("alt", first or "")
    second = show.get_by_role("img").get_attribute("alt")
    assert {first, second} == {"beach1.png", "beach2.png"}
    app.keyboard.press("ArrowRight")  # endless: from the start again
    expect(position).to_have_text("1 / 2")

    # the shortest display time, then it runs by itself
    for _ in range(3):
        app.keyboard.press("-")
    expect(show.get_by_role("status")).to_have_text("Anzeigedauer 2 s")
    app.keyboard.press(" ")
    expect(show).not_to_have_attribute("data-paused", "true")
    expect(position).to_have_text("2 / 2", timeout=5_000)

    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    # the selection's button plays only the selection, the toolbar's the whole filter
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_role("region", name="Auswahl").get_by_role("button", name="▶ Diashow").click()
    expect(position).to_have_text("1 / 1")
    expect(show.get_by_role("img")).to_have_attribute("alt", "beach1.png")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    expect(app.get_by_text("2 ausgewählt")).to_be_visible()  # the selection stays
    _start_filter_slideshow(app)
    expect(position).to_have_text("1 / 2")
    app.keyboard.press("Escape")

    # a filter of only rejected images has no show
    app.get_by_label("Abgelehnte Bilder").select_option("only")
    expect(_count(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_title(re.compile("nur abgelehnte Bilder"))).to_be_disabled()


def test_slideshow_plays_more_images_than_are_loaded(
    app: Page, e2e_database: DatabaseSettings, media_root: Path
) -> None:
    folder = media_root / "many"
    folder.mkdir(exist_ok=True)
    data = _catalog_data(media_root)
    for n in range(125):
        path = folder / f"n{n:03}.png"
        Image.new("RGB", (16, 16), (n, 0, 0)).save(path)
        data.images.append(
            DtImage(
                id=100 + n,
                film_id=2,
                filename=path.name,
                version=0,
                source_path=str(path),
                local_path=path,
                width=16,
                height=16,
                taken_at=datetime(2024, 1, 1),
                imported_at=None,
                changed_at=None,
                rating=0,
                rejected=False,
                color_labels=(),
                camera=CameraData(),
            )
        )
    run_async(_reset_catalog(e2e_database, data))
    app.reload()
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(_count(app)).to_have_text(re.compile(r"^128 Bilder"))
    expect(_count(app)).to_have_attribute("title", "120 davon geladen")

    show = _start_filter_slideshow(app)
    position = show.get_by_label("Position")
    expect(position).to_have_text("1 / 128")
    app.keyboard.press(" ")
    app.keyboard.press("End")  # beyond the loaded tiles: fetched for the show
    expect(position).to_have_text("128 / 128")
    expect(show.get_by_role("img")).to_be_visible()
    app.keyboard.press("ArrowLeft")
    expect(position).to_have_text("127 / 128")
    app.keyboard.press("Home")
    expect(position).to_have_text("1 / 128")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    shutil.rmtree(folder)


def test_slideshow_rates_rejects_and_shows_its_controls(app: Page, media_root: Path) -> None:
    show = _start_filter_slideshow(app)
    position = show.get_by_label("Position")
    app.keyboard.press(" ")
    image = show.get_by_role("img")
    rejected = image.get_attribute("alt") or ""

    # the rating keys act on the shown image; the new value shows in the corner
    app.keyboard.press("2")
    info = show.get_by_label("Bildinfo")
    expect(info.get_by_label("2 von 5 Sternen")).to_be_visible()
    expect(info).to_contain_text("1 / 3")

    # R: the image leaves the show at once
    app.keyboard.press("r")
    expect(show.get_by_role("status")).to_have_text("Abgelehnt – im Raster rückgängig")
    expect(position).to_have_text("1 / 2")
    expect(image).not_to_have_attribute("alt", rejected)
    rated = image.get_attribute("alt") or ""
    # the change of image fades (the default transition)
    expect(image).to_have_attribute("style", re.compile("slideshow-fade-in"))
    app.keyboard.press("4")
    expect(info.get_by_label("4 von 5 Sternen")).to_be_visible()

    # I: the full overlay with name and folder, then off
    app.keyboard.press("i")
    expect(info).to_contain_text(rated)
    expect(info).to_contain_text(str(media_root))
    app.keyboard.press("i")
    expect(show.get_by_role("status")).to_have_text("Einblendung: aus")

    # the controls appear when the mouse moves
    bar = show.get_by_role("toolbar", name="Diashow-Steuerung")
    app.mouse.move(300, 300)
    app.mouse.move(320, 320)
    expect(bar).to_have_css("opacity", "1")
    bar.get_by_role("button", name="Nächstes Bild").click()
    expect(position).to_have_text("2 / 2")
    bar.get_by_role("button", name="Weiter").click()
    expect(show).not_to_have_attribute("data-paused", "true")
    bar.get_by_role("button", name="Pause").click()
    expect(show).to_have_attribute("data-paused", "true")
    bar.get_by_role("button", name="Diashow beenden").click()
    expect(show).to_be_hidden()

    # the tiles show what the show changed
    tile = app.locator("figure").filter(has_text=rated)
    expect(tile.get_by_label("4 von 5 Sternen")).to_be_visible()
    tile = app.locator("figure").filter(has_text=rejected)
    expect(tile.get_by_title("Ablehnung aufheben (R)")).to_be_visible()


def test_slideshow_without_loop_stops_at_the_end(app: Page) -> None:
    app.evaluate(
        "localStorage.setItem('yamm.slideshow.yamm_e2e',"
        " JSON.stringify({loop: false, transition: 'cut'}))"
    )
    show = _start_filter_slideshow(app)
    position = show.get_by_label("Position")
    expect(show.get_by_role("img")).not_to_have_attribute("style", re.compile("fade"))
    app.keyboard.press("End")
    expect(position).to_have_text("3 / 3")
    app.keyboard.press("ArrowRight")
    again = show.get_by_role("button", name="Ende – ↻ nochmal")
    expect(again).to_be_visible()
    again.click()
    expect(position).to_have_text("1 / 3")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()


def test_slideshow_start_dialog_and_lightbox_key(app: Page) -> None:
    # Shift+click asks for the settings first; they are kept for the next show
    app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click(modifiers=["Shift"])
    dialog = app.get_by_role("dialog", name="Diashow starten")
    expect(dialog).to_contain_text("alle Bilder des Filters")
    dialog.get_by_label("Anzeigedauer").select_option("15")
    dialog.get_by_label("Einblendung").select_option("full")
    dialog.get_by_label("Vollbild beim Start").uncheck()
    dialog.get_by_role("button", name="▶ Starten").click()
    show = _slideshow(app)
    expect(show.get_by_label("Position")).to_have_text("1 / 3")
    expect(show.get_by_label("Bildinfo")).to_contain_text(".png")  # the full overlay
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click(modifiers=["Shift"])
    expect(dialog.get_by_label("Anzeigedauer")).to_have_value("15")
    expect(dialog.get_by_label("Vollbild beim Start")).not_to_be_checked()
    dialog.get_by_role("button", name="Abbrechen").click()
    expect(dialog).to_be_hidden()

    # S in the lightbox: the same images, from the one shown on
    app.get_by_role("img", name="beach1.png").click()
    lightbox = app.get_by_role("dialog").filter(has_text="S Diashow")
    expect(lightbox).to_be_visible()
    app.keyboard.press("s")
    expect(show.get_by_role("img")).to_have_attribute("alt", "beach1.png")
    expect(show.get_by_label("Position")).to_have_text(re.compile(r"^\d / 3$"))
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    expect(lightbox).to_be_visible()  # back where the show started
    app.keyboard.press("Escape")


def test_slideshow_of_a_collection_a_series_and_the_address(app: Page, server: LiveServer) -> None:
    # a collection: its ▶ plays its filter, whatever the catalog view shows
    panel = app.get_by_role("region", name="Sammlungen")
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(app, "Strände")
    _tag_checkbox(app, "Beach").uncheck()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
    panel.get_by_role("button", name="Strände als Diashow").click()
    show = _slideshow(app)
    expect(show.get_by_label("Position")).to_have_text("1 / 2")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()

    # the address starts the collection's show when the page loads; Esc goes back
    (collection,) = app.request.get(f"{server.url}/api/catalog/collections").json()
    app.goto(f"{server.url}/#slideshow?collection={collection['id']}&seconds=2")
    expect(show.get_by_label("Position")).to_have_text(re.compile(r"^\d / 2$"))
    app.mouse.move(300, 300)
    app.mouse.move(320, 320)  # the controls show the display time of the address
    expect(show.get_by_role("toolbar").get_by_label("Anzeigedauer")).to_have_text("2 s")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()
    assert "#slideshow" not in app.url
    app.goto(f"{server.url}/#slideshow?collection=999999")
    expect(app.get_by_role("alert")).to_contain_text("Die Sammlung 999999 gibt es nicht.")
    expect(show).to_have_count(0)

    # a series: the ▶ on its card in the overview
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    for name in ("beach1.png", "city.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Gemischt")
    app.get_by_role("tab", name="Serien").click()
    app.get_by_role("button", name="„Gemischt“ als Diashow").click()
    expect(show.get_by_label("Position")).to_have_text("1 / 2")
    app.keyboard.press("Escape")
    expect(show).to_be_hidden()


def _save_collection(page: Page, tag: str, name: str) -> Locator:
    """Save the images of ``tag`` as a collection; return the collections panel."""
    panel = page.get_by_role("region", name="Sammlungen")
    _tag_checkbox(page, tag).check()
    expect(_count(page)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(page, name)
    _tag_checkbox(page, tag).uncheck()
    expect(_count(page)).to_have_text(re.compile(r"^3 Bilder"))
    return panel


def _shown_seconds(page: Page) -> Locator:
    """Show the controls of the running show and return its display time."""
    expect(_slideshow(page).get_by_role("img")).to_be_visible()
    page.mouse.move(300, 300)
    page.mouse.move(320, 320)
    return _slideshow(page).get_by_role("toolbar").get_by_label("Anzeigedauer")


def test_a_collection_keeps_its_own_slideshow_settings(app: Page, server: LiveServer) -> None:
    panel = _save_collection(app, "Beach", "Strände")
    play = panel.get_by_role("button", name="Strände als Diashow")
    dialog = app.get_by_role("dialog", name="Diashow starten")
    keep = dialog.get_by_label("Einstellungen bei dieser Sammlung speichern")
    show = _slideshow(app)

    def stored() -> dict | None:
        (collection,) = app.request.get(f"{server.url}/api/catalog/collections").json()
        return collection["slideshow"]

    # the filter's show offers no such thing
    app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click(modifiers=["Shift"])
    expect(dialog).to_be_visible()
    expect(keep).to_have_count(0)
    dialog.get_by_role("button", name="Abbrechen").click()

    play.click(modifiers=["Shift"])
    expect(keep).not_to_be_checked()
    dialog.get_by_label("Anzeigedauer").select_option("30")
    keep.check()
    dialog.get_by_role("button", name="▶ Starten").click()
    expect(show).to_be_visible()
    expect(_shown_seconds(app)).to_have_text("30 s")
    app.keyboard.press("+")  # for this show only
    expect(_shown_seconds(app)).to_have_text("60 s")
    app.keyboard.press("Escape")
    settings = stored()
    assert settings is not None and settings["seconds"] == 30
    assert app.evaluate("localStorage.getItem('yamm.slideshow.yamm_e2e')") is None

    # in a browser without any settings, too; other shows keep the browser's
    app.reload()
    play.click()
    expect(_shown_seconds(app)).to_have_text("30 s")
    app.keyboard.press("Escape")
    _start_filter_slideshow(app)
    expect(_shown_seconds(app)).to_have_text("6 s")
    app.keyboard.press("Escape")

    # unticked: the browser's settings apply again
    play.click(modifiers=["Shift"])
    expect(keep).to_be_checked()
    expect(dialog.get_by_label("Anzeigedauer")).to_have_value("30")
    keep.uncheck()
    dialog.get_by_label("Anzeigedauer").select_option("8")
    dialog.get_by_role("button", name="▶ Starten").click()
    expect(_shown_seconds(app)).to_have_text("8 s")
    app.keyboard.press("Escape")
    assert stored() is None


def test_a_running_slideshow_becomes_a_video(app: Page, media_root: Path) -> None:
    show_settings = {"seconds": 2, "transition": "cut", "fit": "cover", "fullscreen": False}
    app.evaluate(
        "s => localStorage.setItem('yamm.slideshow.yamm_e2e', JSON.stringify(s))", show_settings
    )
    videos: list[Path] = []
    try:
        app.get_by_role("img", name="beach1.png").click()
        lightbox = app.get_by_role("dialog").filter(has_text="S Diashow")
        expect(lightbox).to_be_visible()
        app.keyboard.press("s")
        show = _slideshow(app)
        expect(show.get_by_label("Position")).to_have_text(re.compile(r"^\d / 3$"))
        app.mouse.move(300, 300)
        app.mouse.move(320, 320)
        show.get_by_role("button", name="🎞 Video…").click()
        expect(show).to_have_count(0)

        # the dialog starts like the show, on a 16:9 screen
        dialog = app.get_by_role("dialog", name="Video aus Bildern")
        expect(dialog.get_by_role("heading")).to_contain_text("Video aus der Diashow")
        expect(dialog.get_by_label("Art")).to_have_value("slideshow")
        expect(dialog.get_by_label("Sekunden pro Bild")).to_have_value("2")
        expect(dialog.get_by_label("Übergang")).to_have_value("cut")
        expect(dialog.get_by_label("Einpassen")).to_have_value("cover")
        expect(dialog.get_by_label("Größe")).to_have_value("1080")
        expect(dialog.get_by_label("Wiederholen")).to_have_count(0)
        result = dialog.get_by_label("Ergebnis")
        expect(result).to_have_text("3 Bilder → 180 Frames · 6 s")
        dialog.get_by_label("Bildrate").select_option("25")
        dialog.get_by_label("Sekunden pro Bild").fill("1")
        dialog.get_by_label("Größe").select_option("720")
        dialog.get_by_label("Einpassen").select_option("blur")
        dialog.get_by_label("Dateiname").fill("show")
        expect(result).to_have_text("3 Bilder → 75 Frames · 3 s")
        dialog.get_by_role("button", name="Video erstellen").click()
        expect(dialog).to_contain_text("Fertig: show.mp4", timeout=30_000)
        videos = list(media_root.rglob("show.mp4"))
        assert len(videos) == 1
        dialog.get_by_role("button", name="Schließen").click()
        expect(lightbox).to_be_visible()  # back where the show started
        app.wait_for_timeout(500)  # and it stays: the grid reloads once the lightbox is closed
        expect(lightbox).to_be_visible()
        expect(lightbox.get_by_role("img", name="beach1.png").first).to_be_visible()
        app.keyboard.press("Escape")
        expect(_count(app)).to_have_text(re.compile(r"^4 Bilder"))

        # an image sequence keeps its own settings
        app.get_by_role("checkbox", name="beach1.png auswählen").click()
        _menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        expect(dialog.get_by_label("Art")).to_have_value("sequence")
        expect(dialog.get_by_label("Bilder pro Sekunde")).to_have_value("4")
        dialog.get_by_label("Art").select_option("slideshow")
        expect(dialog.get_by_label("Größe")).to_have_value("720")  # as last time
        expect(dialog.get_by_label("Einpassen")).to_have_value("blur")
    finally:
        for video in videos:
            video.unlink(missing_ok=True)


def test_the_filter_and_a_collection_offer_a_slideshow_video(app: Page, server: LiveServer) -> None:
    panel = _save_collection(app, "Beach", "Strände")
    dialog = app.get_by_role("dialog", name="Video aus Bildern")
    app.get_by_role("button", name="Video aus allen Bildern des Filters").click()
    expect(dialog.get_by_label("Ergebnis")).to_have_text("3 Bilder → 540 Frames · 18 s")
    app.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    # a collection with settings of its own: the video looks like its show
    (collection,) = app.request.get(f"{server.url}/api/catalog/collections").json()
    app.request.patch(
        f"{server.url}/api/catalog/collections/{collection['id']}",
        data={"slideshow": {"seconds": 10, "fit": "cover"}},
    )
    app.reload()
    panel.get_by_role("button", name="Video aus „Strände“").click()
    expect(dialog.get_by_role("heading")).to_contain_text("Sammlung „Strände“")
    expect(dialog.get_by_label("Ergebnis")).to_have_text("2 Bilder → 600 Frames · 20 s")
    expect(dialog.get_by_label("Einpassen")).to_have_value("cover")


def test_slideshow_plays_videos_and_skips_unplayable_ones(app: Page, media_root: Path) -> None:
    clips = media_root / "clips"
    clips.mkdir(exist_ok=True)
    make_video(clips / "a.webm", seconds=5)
    make_video(clips / "b.webm", seconds=5)
    make_video(clips / "c.wmv", seconds=1)  # no browser plays it
    settings = "localStorage.setItem('yamm.slideshow.yamm_e2e', JSON.stringify(%s))"
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(clips), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("3 neu · 0 schon im Katalog")).to_be_visible()
        app.get_by_role("tab", name="Katalog").click()
        _more_filters(app)
        app.get_by_label("Art der Dateien").select_option("video")
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

        # at most 2 s of each 5 s video, muted; the wmv drops out of the show
        app.evaluate(settings % "{video: 'max', videoMaxSeconds: 2, transition: 'cut'}")
        app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
        show = _slideshow(app)
        position = show.get_by_label("Position")
        player = show.locator("video")
        expect(position).to_have_text(re.compile(r"/ 2$"), timeout=15_000)
        expect(player).to_have_attribute("poster", re.compile("thumbnail"))
        assert player.evaluate("v => v.muted")
        first = player.get_attribute("aria-label")
        assert first in {"a.webm", "b.webm"}
        # the next one well before the first video's end
        expect(player).not_to_have_attribute("aria-label", first or "", timeout=4_500)
        app.keyboard.press("Escape")
        expect(show).to_be_hidden()

        # "to the end" (the default): the next one once the 5 s video ended, not before
        app.evaluate(settings % "{transition: 'cut'}")
        app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
        expect(player).to_have_attribute("aria-label", re.compile(r"\.webm$"), timeout=15_000)
        first = player.get_attribute("aria-label")
        started = time.monotonic()
        expect(player).not_to_have_attribute("aria-label", first or "", timeout=12_000)
        assert time.monotonic() - started > 3  # no display time cut the video short
        app.keyboard.press("Escape")
        expect(show).to_be_hidden()

        # "skip": a show of only videos has nothing to show
        app.evaluate(settings % "{video: 'skip'}")
        app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
        expect(app.get_by_role("alert")).to_contain_text("Keine Bilder für die Diashow")
        expect(show).to_have_count(0)
    finally:
        for file in clips.iterdir():
            file.unlink()
        clips.rmdir()


def _shown_names(page: Page, show: Locator, count: int) -> list[str]:
    """Page through a paused show and return the names of its images in order."""
    position = show.get_by_label("Position")
    names = []
    for n in range(1, count + 1):
        expect(position).to_have_text(f"{n} / {count}")
        names.append(show.get_by_role("img").get_attribute("alt") or "")
        page.keyboard.press("ArrowRight")
    return names


def _grid_names(page: Page, tiles: Locator, count: int) -> list[str]:
    """Names of the grid's images, read once the re-sorted grid has settled."""
    expect(tiles).to_have_count(count)
    for _ in range(50):
        names = tiles.evaluate_all("imgs => imgs.map(i => i.alt)")
        if len(names) == count and all(names):
            return names
        page.wait_for_timeout(100)
    raise AssertionError(f"the grid does not show {count} images")


def test_slideshow_follows_the_order_of_the_grid(app: Page) -> None:
    tiles = app.locator("main li figure").get_by_role("img")
    orders = {
        "taken": ["beach1.png", "beach2.png", "city.png"],
        "name": ["beach1.png", "beach2.png", "city.png"],
        "rating": ["city.png", "beach1.png", "beach2.png"],
        "taken_desc": ["city.png", "beach2.png", "beach1.png"],
    }
    for order, expected in orders.items():
        _sort_button(app, order).click()
        expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))
        for i, name in enumerate(expected):  # the grid in the new order
            expect(tiles.nth(i)).to_have_attribute("alt", name)
        grid = _grid_names(app, tiles, 3)
        show = _start_filter_slideshow(app)
        app.keyboard.press(" ")
        assert _shown_names(app, show, 3) == grid, order
        app.keyboard.press("Escape")
        expect(show).to_be_hidden()

    # the selection in the order of the grid, whatever the order of the clicks
    grid = tiles.evaluate_all("imgs => imgs.map(i => i.alt)")
    for name in reversed(grid):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    app.get_by_role("region", name="Auswahl").get_by_role("button", name="▶ Diashow").click()
    show = _slideshow(app)
    expect(show.get_by_role("img")).to_be_visible()
    app.keyboard.press(" ")
    assert _shown_names(app, show, 3) == grid
    app.keyboard.press("Escape")

    # a series in its own order (the order of the series view)
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Alle")
    app.get_by_role("tab", name="Serien").click()
    app.get_by_role("button", name="„Alle“ im Katalog öffnen").click()
    expect(app.get_by_role("status", name="Serie")).to_contain_text("Alle")
    expect(tiles).to_have_count(3)
    series = tiles.evaluate_all("imgs => imgs.map(i => i.alt)")
    app.get_by_role("tab", name="Serien").click()
    app.get_by_role("button", name="„Alle“ als Diashow").click()
    expect(show.get_by_role("img")).to_be_visible()
    app.keyboard.press(" ")
    assert _shown_names(app, show, 3) == series
    app.keyboard.press("Escape")


def _tiles(page: Page) -> Locator:
    """Return the thumbnails of the grid in their order."""
    return page.locator("main ul.grid figure img")


def _expect_order(page: Page, *names: str) -> None:
    expect(_tiles(page)).to_have_count(len(names))
    for index, name in enumerate(names):
        expect(_tiles(page).nth(index)).to_have_attribute("alt", name)


def test_an_album_keeps_the_order_made_by_hand(app: Page, server: LiveServer) -> None:
    panel = app.get_by_role("region", name="Sammlungen")
    _expect_order(app, "city.png", "beach2.png", "beach1.png")  # newest first
    for name in ("beach1.png", "city.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▦ Zu Album …").click()
    dialog = app.get_by_role("dialog", name="Zu Album hinzufügen")
    dialog.get_by_label("Name des neuen Albums").fill("Reise")
    dialog.get_by_role("button", name="Anlegen").click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_text("2 Bilder zum Album „Reise“ hinzugefügt.")).to_be_visible()

    # more images go to the end, the ones it has stay where they are
    for name in ("beach1.png", "beach2.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="▦ Zu Album …").click()
    dialog.get_by_role("list", name="Alben").get_by_role("button", name="Reise").click()
    expect(
        app.get_by_text("1 Bild zum Album „Reise“ hinzugefügt, 1 war schon drin.")
    ).to_be_visible()

    panel.get_by_role("button", name="Reise", exact=True).click()
    expect(app.get_by_role("status", name="Album")).to_contain_text("3 Bilder im Album")
    _expect_order(app, "city.png", "beach1.png", "beach2.png")
    save = panel.get_by_role("button", name="+ Filter speichern")
    expect(save).to_be_disabled()  # the filter saved would show the whole catalog

    # drag the last image to the front, then move it on with the buttons
    _tiles(app).nth(2).drag_to(_tiles(app).nth(0))
    _expect_order(app, "beach2.png", "city.png", "beach1.png")
    expect(app.get_by_label("beach2.png: Platz 1 im Album")).to_be_visible()
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    order = app.get_by_role("group", name="Reihenfolge im Album")
    order.get_by_role("button", name="→").click()
    _expect_order(app, "city.png", "beach2.png", "beach1.png")
    expect(order.get_by_role("button", name="→")).to_be_enabled()
    order.get_by_role("button", name="⇤").click()
    _expect_order(app, "beach2.png", "city.png", "beach1.png")

    app.reload()  # kept in the database, the album stays open
    _expect_order(app, "beach2.png", "city.png", "beach1.png")

    # another order only shows it differently
    _sort_button(app, "name").click()
    _expect_order(app, "beach1.png", "beach2.png", "city.png")
    app.get_by_role("button", name="Reihenfolge des Albums zeigen").click()
    _expect_order(app, "beach2.png", "city.png", "beach1.png")

    # sorting the album writes its order
    app.get_by_label("Album sortieren").select_option("reverse")
    _expect_order(app, "beach1.png", "city.png", "beach2.png")
    app.get_by_label("Album sortieren").select_option("name")
    answer(app)
    _expect_order(app, "beach1.png", "beach2.png", "city.png")

    # out of the album, not out of the catalog
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    app.get_by_role("button", name="Aus Album nehmen").click()
    _expect_order(app, "beach1.png", "city.png")
    expect(app.get_by_role("status", name="Album")).to_contain_text("2 Bilder im Album")

    panel.get_by_role("button", name="Reise umbenennen").click()
    answer(app, "Fahrt")
    expect(app.get_by_role("button", name="▦ Album: Fahrt ✕")).to_be_visible()
    panel.get_by_role("button", name="Fahrt löschen").click()
    answer(app)
    expect(app.get_by_role("status", name="Album")).to_have_count(0)
    expect(panel.get_by_text("Noch keine")).to_be_visible()
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    _expect_order(app, "city.png", "beach2.png", "beach1.png")


def test_an_empty_album_and_the_way_back(app: Page) -> None:
    panel = app.get_by_role("region", name="Sammlungen")
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Album").click()
    answer(app, "Leer")
    expect(app.get_by_text("Das Album ist noch leer.")).to_be_visible()
    app.get_by_role("button", name="▦ Album: Leer ✕").click()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))  # the filter from before
    expect(_tag_checkbox(app, "Beach")).to_be_checked()


def test_an_album_plays_in_its_order(app: Page, server: LiveServer) -> None:
    images = app.request.get(f"{server.url}/api/catalog/images?order=name").json()["images"]
    ids = {image["filename"]: image["id"] for image in images}
    names = ["beach2.png", "city.png", "beach1.png"]
    album = app.request.post(
        f"{server.url}/api/catalog/collections",
        data={"name": "Reise", "image_ids": [ids[n] for n in names]},
    ).json()
    # the browser mixes its shows: an album keeps its order nevertheless
    app.evaluate("localStorage.setItem('yamm.slideshow.yamm_e2e', '{\"shuffle\": true}')")
    app.reload()
    show = _slideshow(app)

    def expect_the_order() -> None:
        expect(show.get_by_label("Position")).to_have_text("1 / 3")
        app.keyboard.press("Space")
        for index, name in enumerate(names):
            if index:
                app.keyboard.press("ArrowRight")
            expect(show.get_by_label("Position")).to_have_text(f"{index + 1} / 3")
            expect(show.locator(f'img[src*="/images/{ids[name]}/"]').first).to_be_visible()
        app.keyboard.press("Escape")
        expect(show).to_be_hidden()

    panel = app.get_by_role("region", name="Sammlungen")
    panel.get_by_role("button", name="Reise als Diashow").click()
    expect_the_order()
    panel.get_by_role("button", name="Reise", exact=True).click()
    expect(app.get_by_role("status", name="Album")).to_be_visible()
    app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
    expect_the_order()
    app.goto(f"{server.url}/#slideshow?collection={album['id']}")
    expect_the_order()
    stored = app.evaluate("localStorage.getItem('yamm.slideshow.yamm_e2e')")
    assert '"shuffle": true' in stored or '"shuffle":true' in stored


def test_variants_have_a_filter_and_the_badge_opens_their_group(app: Page) -> None:
    for name in ("beach1.png", "city.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    _menu(app, "Ordnen")
    app.get_by_role("button", name="≠ Varianten").click()
    badge = app.get_by_role("button", name="city.png: Variante in einer Gruppe mit 2 Bildern")
    expect(badge).to_be_visible()

    _more_filters(app)
    app.get_by_label("Varianten", exact=True).select_option("only")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_role("img", name="beach2.png")).to_have_count(0)
    app.get_by_label("Varianten", exact=True).select_option("all")
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    # the badge shows its group whatever the filter; ✕ brings the filter back
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_role("button", name="beach1.png: Variante in einer Gruppe mit 2 Bildern").click()
    expect(app.get_by_role("img", name="city.png")).to_be_visible()
    expect(app.get_by_role("img", name="beach2.png")).to_have_count(0)
    app.get_by_role("button", name=re.compile(r"^≠ Variantengruppe \d+ ✕$")).click()
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)


def test_topics_are_made_of_the_chosen_images(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    run_async(_set_clip_embeddings(e2e_database, {media_root / rel: 0 for rel in FILES}))
    app.reload()
    _tag_checkbox(app, "Beach").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

    app.get_by_role("tab", name="Themen").click()
    app.get_by_role("button", name="Themen berechnen").click()
    summary = app.get_by_text("1 Themen mit 3 von 3 analysierten Bildern")
    expect(summary).to_be_visible()

    # the catalog filter has two images: too few, the topics stay
    app.get_by_label("Grundlage").select_option("filter")
    expect(app.get_by_text("Katalogfilter: Beach")).to_be_visible()
    app.get_by_role("button", name="Neu berechnen").click()
    expect(app.get_by_text("Zu wenige analysierte Bilder in dieser Auswahl")).to_be_visible()
    expect(summary).to_be_visible()


async def _untag_all(db: DatabaseSettings) -> None:
    """Take all tags off the images, so topics are only numbered."""
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            await session.execute(text("DELETE FROM catalog_image_tags"))
    finally:
        await engine.dispose()


def test_names_are_suggested_for_topics(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    run_async(_set_clip_embeddings(e2e_database, {media_root / rel: 2 for rel in FILES}))
    run_async(_untag_all(e2e_database))
    app.reload()
    app.get_by_role("tab", name="Themen").click()
    app.get_by_role("button", name="Themen berechnen").click()
    topics = app.locator("main ul > li")
    expect(topics).to_have_count(1)
    expect(topics.first).to_contain_text("Thema 1")

    app.get_by_role("button", name="✨ Namen vorschlagen (1)").click()
    best = topics.first.get_by_role("button", name="Thema 1 „Blue“ nennen")
    expect(best).to_be_visible()  # the title that fits the images; not applied yet
    expect(app.get_by_role("status")).to_contain_text("fertig: 1 Themen mit Vorschlägen")
    expect(app.get_by_role("button", name=re.compile("Namen vorschlagen"))).to_have_count(0)
    topics.first.get_by_role("button", name="2 weitere").click()
    topics.first.get_by_role("button", name="Thema 1 „Green“ nennen").click()
    expect(topics.first.locator("strong")).to_have_text("Green")
    expect(best).to_have_count(0)
    app.reload()
    expect(topics.first.locator("strong")).to_have_text("Green")


def test_names_of_folders_become_tags(app: Page, media_root: Path) -> None:
    app.reload()  # a filter of "ge 0" is kept, the tab list is fresh
    app.get_by_role("tab", name="Namen").click()
    rules = app.get_by_role("form", name="Ordnerregeln")
    rules.get_by_role("button", name="+ Ordner").click()
    rules.get_by_label("Ordner 1", exact=True).fill(str(media_root))
    rules.locator("select").first.select_option("artist")
    rules.get_by_role("button", name="Speichern und Namen suchen").click()
    # the folders a and b, and the plain tags of the catalog
    table = app.get_by_role("table", name="Namen")
    row = table.get_by_role("row").filter(has=app.get_by_role("button", name="▸ a", exact=True))
    expect(row).to_contain_text("artist › a")
    expect(row).to_contain_text("neu")
    app.get_by_label("nur zu prüfen").check()
    expect(table).to_contain_text("Tag ohne Serie")
    app.get_by_label("nur zu prüfen").uncheck()
    row.get_by_role("checkbox").check()
    app.get_by_role("button", name="✓ Freigeben (1)").click()
    expect(app.get_by_role("status")).to_contain_text("2 Tags an 2 Bilder vergeben")
    # an ignored name that is forgotten is proposed anew
    other = table.get_by_role("row").filter(has=app.get_by_role("button", name="▸ b", exact=True))
    other.get_by_role("checkbox").check()
    app.get_by_role("button", name="Ignorieren (1)").click()
    app.get_by_role("button", name="Ignoriert (1)").click()
    other.get_by_role("checkbox").check()
    app.get_by_role("button", name="Vergessen (1)").click()
    expect(app.get_by_role("button", name="Ignoriert (0)")).to_be_visible()
    app.get_by_role("button", name=re.compile("^Vorgeschlagen")).click()
    expect(other).to_be_visible()
    app.get_by_role("button", name=re.compile("^Freigegeben")).click()
    # the name leads to its images; the tag says where it comes from
    table.get_by_role("button", name="artist › a").click()
    expect(app.locator(f"[title*='{NAME_SOURCE}']")).to_have_count(2)
    # taking the name back removes its tags
    app.get_by_role("tab", name="Namen").click()
    app.get_by_role("button", name=re.compile("^Freigegeben")).click()
    table.get_by_role("checkbox").first.check()
    app.get_by_role("button", name="↶ Zurücknehmen (1)").click()
    app.get_by_role("button", name="Entfernen", exact=True).click()
    expect(app.get_by_role("button", name="Freigegeben (0)")).to_be_visible()
    app.get_by_role("tab", name="Katalog", exact=True).click()
    expect(app.locator(f"[title*='{NAME_SOURCE}']")).to_have_count(0)


def test_rename_files_with_a_preview_and_take_it_back(app: Page, media_root: Path) -> None:
    folder = media_root / "umbenennen"
    folder.mkdir()
    for name in ("Ciri 10.png", "lara_276295.png", "lara_311811.png"):
        Image.new("RGB", (30, 20), "maroon").save(folder / name)
    try:
        app.get_by_role("tab", name="Ordner").click()
        picker = app.get_by_role("navigation", name="Ordner")
        picker.get_by_role("button", name="Aufklappen").first.click()
        picker.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="In Katalog aufnehmen").click()
        expect(app.get_by_text("3 neu · 0 schon im Katalog")).to_be_visible()

        app.get_by_role("button", name="Aa Dateinamen vereinheitlichen …").click()
        dialog = app.get_by_role("dialog", name="Dateinamen vereinheitlichen")
        preview = dialog.get_by_role("table", name="Vorschau")
        expect(preview).to_contain_text("lara-001.png")
        expect(preview).to_contain_text("lara-002.png")
        # a name given by hand
        preview.get_by_role("button", name="ciri_10.png").click()
        dialog.get_by_label("Neuer Name").fill("ciri_am_see")
        dialog.get_by_label("Neuer Name").press("Enter")
        expect(preview).to_contain_text("ciri_am_see.png")
        expect(dialog.get_by_text(re.compile(r"^3 Bilder: 3 werden umbenannt"))).to_be_visible()
        dialog.get_by_role("button", name="Umbenennen (3)").click()
        expect(app.get_by_text(re.compile(r"Umbenannt: 3 Bilder"))).to_be_visible()
        assert sorted(p.name for p in folder.iterdir()) == [
            "ciri_am_see.png",
            "lara-001.png",
            "lara-002.png",
        ]

        _admin(app, "↶ Verlauf …")
        history = app.get_by_role("dialog", name="Verlauf")
        runs = history.get_by_role("region", name="Umbenennungen")
        runs.get_by_role("button", name="↶ Zurücknehmen").click()
        expect(runs.get_by_text("3 Dateien zurückbenannt.")).to_be_visible()
        assert sorted(p.name for p in folder.iterdir()) == [
            "Ciri 10.png",
            "lara_276295.png",
            "lara_311811.png",
        ]
        history.get_by_role("button", name="Schließen").click()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def _tag_artists(db: DatabaseSettings, tags: dict[str, list[str]]) -> None:
    """Give the images (by file name) these tags."""
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            for filename, paths in tags.items():
                image = await session.scalar(
                    select(CatalogImage.id).where(CatalogImage.filename == filename)
                )
                assert image is not None, filename
                await assign_tags(session, [image], paths)
    finally:
        await engine.dispose()


def test_artist_overview(app: Page, e2e_database: DatabaseSettings) -> None:
    run_async(
        _tag_artists(
            e2e_database,
            {
                "beach1.png": ["artist|Ann"],
                "beach2.png": ["artist|Ann|sketches"],
                "city.png": ["artist|the Bob"],
            },
        )
    )
    app.get_by_role("tab", name="Artists").click()
    expect(app.get_by_text("2 Artists · 3 Bilder")).to_be_visible()
    letters = app.get_by_role("navigation", name="Buchstaben")
    # "the Bob" is sorted under B
    expect(letters.get_by_role("button", name="B", exact=True)).to_be_enabled()
    expect(letters.get_by_role("button", name="T", exact=True)).to_be_disabled()
    ann = app.get_by_role("listitem").filter(has=app.get_by_role("button", name="Menü zu Ann"))

    # the search leaves out spaces and signs
    app.get_by_label("Artist suchen").fill("thebo")
    expect(app.get_by_text("1 von 2 Artists")).to_be_visible()
    expect(ann).to_have_count(0)
    app.get_by_label("Artist suchen").fill("")

    # pinned artists stand on top as well
    app.get_by_role("button", name="the Bob anheften").click()
    pinned = app.get_by_role("region", name="Angeheftet")
    expect(pinned.get_by_role("button", name="Menü zu the Bob")).to_be_visible()

    # a cover chosen by hand, then back to the best rated image
    ann.get_by_role("button", name="Menü zu Ann").click()
    app.get_by_role("menuitem", name="Titelbild wählen …").click()
    dialog = app.get_by_role("dialog", name="Titelbild von Ann wählen")
    expect(dialog.get_by_role("button")).to_have_count(3)  # two images and "Schließen"
    dialog.get_by_role("button").nth(1).click()
    expect(dialog).to_have_count(0)
    ann.get_by_role("button", name="Menü zu Ann").click()
    expect(app.get_by_role("menuitem", name="Titelbild zurücksetzen")).to_be_enabled()
    app.get_by_role("menuitem", name="Titelbild zurücksetzen").click()
    ann.get_by_role("button", name="Menü zu Ann").click()
    expect(app.get_by_role("menuitem", name="Titelbild zurücksetzen")).to_be_disabled()
    app.keyboard.press("Escape")

    # a click opens the catalog with the artist, its sub-tags included
    ann.get_by_role("button", name=re.compile("^Ann")).first.click()
    expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    # through the artist field of the filter (specs/artist-filter.md), not as tags
    expect(app.get_by_role("button", name="Artist Ann entfernen")).to_be_visible()


def _approve_folder_artist(app: Page, media_root: Path) -> None:
    """Make the folder ``a`` of the media root the approved artist "a"."""
    app.reload()
    app.get_by_role("tab", name="Namen").click()
    rules = app.get_by_role("form", name="Ordnerregeln")
    rules.get_by_role("button", name="+ Ordner").click()
    rules.get_by_label("Ordner 1", exact=True).fill(str(media_root))
    rules.locator("select").first.select_option("artist")
    rules.get_by_role("button", name="Speichern und Namen suchen").click()
    table = app.get_by_role("table", name="Namen")
    row = table.get_by_role("row").filter(has=app.get_by_role("button", name="▸ a", exact=True))
    row.get_by_role("checkbox").check()
    app.get_by_role("button", name="✓ Freigeben (1)").click()
    expect(app.get_by_role("status")).to_contain_text("2 Tags an 2 Bilder vergeben")


def test_artist_opened_from_the_overview(app: Page, media_root: Path) -> None:
    _approve_folder_artist(app, media_root)
    app.get_by_role("tab", name="Artists").click()
    # the letter bar stands in the sidebar
    letters = app.locator("aside").get_by_role("navigation", name="Buchstaben")
    expect(letters.get_by_role("button", name="A", exact=True)).to_be_enabled()
    expect(letters.get_by_role("button", name="B", exact=True)).to_be_disabled()

    card = app.get_by_role("listitem").filter(has=app.get_by_role("button", name="Menü zu a"))
    card.get_by_role("button", name=re.compile("^a")).first.click()
    expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    # the artist's folder is shown in the folder tree, opened and marked, not filtered by
    row = app.get_by_role("region", name="Katalog-Ordner").locator(
        f'[data-folder="{media_root / "a"}"]'
    )
    expect(row).to_be_in_viewport()
    expect(row).to_have_class(re.compile("ring-violet"))
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))

    # closing the artist leads back to the overview
    app.get_by_role("button", name="Artist a entfernen").click()
    expect(app.get_by_role("tab", name="Artists")).to_have_attribute("aria-selected", "true")


def test_folder_menu_of_the_catalog_tree(app: Page, media_root: Path) -> None:
    folders = app.get_by_role("region", name="Katalog-Ordner")
    row = folders.locator(f'[data-folder="{media_root / "b"}"]')
    expect(row).to_be_visible()
    row.click(button="right")
    menu = app.get_by_role("group", name="Aktionen für den Ordner")
    menu.get_by_role("button", name="Nur diesen Ordner zeigen").click()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))

    row.click(button="right")
    menu.get_by_role("button", name="▤ Ordner als Serie").click()
    answer(app)
    expect(folders.get_by_role("status")).to_contain_text("Keine Serie angelegt")

    # renaming runs in the folder view
    row.click(button="right")
    menu.get_by_role("button", name="✎ Umbenennen …").click()
    expect(app.get_by_role("tab", name="Ordner")).to_have_attribute("aria-selected", "true")
    assert "Ordner umbenennen" in answer(app, accept=False)


def _many_names(count: int) -> list[str]:
    """``count`` names spread over the letters A–E (Ann00, Bob01, Cid02, …)."""
    stems = ["Ann", "Bob", "Cid", "Dan", "Eve"]
    return [f"{stems[i % len(stems)]}{i:02d}" for i in range(count)]


async def _add_folders(db: DatabaseSettings, root: Path, names: list[str]) -> None:
    """Catalog entries in sub-folders ``names`` of ``root``/many (no files needed for the tree)."""
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            for name in names:
                folder = str(root / "many" / name)
                path = f"{folder}/x.png"
                session.add(
                    CatalogImage(path=path, source_path=path, folder=folder, filename="x.png")
                )
    finally:
        await engine.dispose()


def test_tag_tree_letter_groups(app: Page, e2e_database: DatabaseSettings) -> None:
    names = _many_names(45)
    run_async(_tag_artists(e2e_database, {"beach1.png": [f"artist|{name}" for name in names]}))
    app.reload()
    group_b = app.get_by_role("button", name="Gruppe B unter artist, 9 Einträge")
    # a long level shows closed groups instead of its tags
    expect(group_b).to_have_attribute("aria-expanded", "false")
    expect(app.get_by_title("artist|Bob01", exact=True)).to_have_count(0)
    group_b.click()
    _tag_checkbox(app, "artist|Bob01").check()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))

    # the quick filter shows the matches flat
    app.get_by_placeholder("Tags filtern …").fill("cid0")
    expect(app.get_by_title("artist|Cid02", exact=True)).to_be_visible()
    expect(app.get_by_role("button", name=re.compile("^Gruppe "))).to_have_count(0)
    app.get_by_placeholder("Tags filtern …").fill("")

    # closing a tag and the open group are remembered per catalog
    app.get_by_title("Places", exact=True).locator("..").get_by_role(
        "button", name="Zuklappen"
    ).click()
    expect(app.get_by_title("Places|City", exact=True)).to_have_count(0)
    keys = app.evaluate(
        "Object.keys(localStorage).filter(k => k.startsWith('yamm.thumbnails.tagTree.'))"
    )
    assert len(keys) == 1, keys  # the key ends with the catalog's database
    app.reload()
    expect(group_b).to_have_attribute("aria-expanded", "true")
    expect(app.get_by_title("Places|City", exact=True)).to_have_count(0)

    # a group closed by hand shows that a chosen tag is in it
    group_b.click()
    expect(group_b.get_by_title("1 gewählt")).to_be_visible()


def test_folder_tree_letter_groups(
    app: Page, e2e_database: DatabaseSettings, media_root: Path
) -> None:
    run_async(_add_folders(e2e_database, media_root, _many_names(45)))
    app.reload()
    folders = app.get_by_role("region", name="Katalog-Ordner")
    folders.get_by_role("button", name="many aufklappen").click()
    group_c = folders.get_by_role("button", name="Gruppe C unter many, 9 Einträge")
    expect(group_c).to_have_attribute("aria-expanded", "false")
    group_c.click()
    expect(folders.get_by_title(str(media_root / "many" / "Cid02"), exact=True)).to_be_visible()
    app.reload()
    expect(group_c).to_have_attribute("aria-expanded", "true")

    # filtering shows the matches flat
    folders.get_by_label("Ordner filtern").fill("eve")
    expect(folders.get_by_role("button", name=re.compile("^Gruppe "))).to_have_count(0)
    expect(folders.get_by_title(str(media_root / "many" / "Eve04"), exact=True)).to_be_visible()


def test_artist_field_of_the_filter(
    app: Page, server: LiveServer, e2e_database: DatabaseSettings
) -> None:
    run_async(
        _tag_artists(
            e2e_database,
            {
                "beach1.png": ["artist|Ann"],
                "beach2.png": ["artist|Ann|sketches", "sunny"],
                "city.png": ["artist|the Bob", "sunny"],
            },
        )
    )
    app.reload()
    field = app.get_by_role("combobox", name="Name suchen")
    field.fill("bo")
    expect(app.get_by_role("option", name=re.compile("^the Bob"))).to_be_visible()
    field.press("Enter")
    expect(app.get_by_role("button", name="Artist the Bob entfernen")).to_be_visible()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))
    expect(field).to_have_value("")

    # a second artist: any of them (Ann with her sub-tag)
    field.fill("an")
    app.get_by_role("option", name=re.compile("^Ann")).click()
    expect(_count(app)).to_have_text(re.compile(r"^3 Bilder"))

    # a tag narrows the artists down (AND), whatever the tags' own match
    _tag_checkbox(app, "sunny").check()
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    _tag_checkbox(app, "sunny").uncheck()

    # Backspace in the empty field takes the last artist out
    field.focus()
    field.press("Backspace")
    expect(app.get_by_role("button", name="Artist Ann entfernen")).to_have_count(0)
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))

    # catalogs without names have no field
    try:
        _set_kind(app, server, CatalogKind.PHOTO)
        expect(_count(app)).to_have_text(re.compile(r"^\d+ Bild"))
        expect(app.get_by_role("combobox", name="Name suchen")).to_have_count(0)
    finally:
        _set_kind(app, server, CatalogKind.MIXED)


async def _name(db: DatabaseSettings, names: list[tuple[str, str]]) -> None:
    """Approved names of ``(kind, tag path)`` on existing tags."""
    engine = create_engine(db)
    try:
        async with create_session_factory(engine)() as session, session.begin():
            for kind, path in names:
                tag = await session.scalar(select(CatalogTag.id).where(CatalogTag.path == path))
                assert tag is not None, path
                session.add(
                    CatalogName(
                        kind=kind, label=path.rpartition("|")[2], state="approved", tag_id=tag
                    )
                )
    finally:
        await engine.dispose()


def test_works_and_characters(app: Page, e2e_database: DatabaseSettings) -> None:
    run_async(
        _tag_artists(
            e2e_database,
            {
                "beach1.png": ["Final Fantasy|Tifa", "artist|Ann"],
                "beach2.png": ["Final Fantasy|Aerith"],
                "city.png": ["Witcher"],
            },
        )
    )
    run_async(
        _name(
            e2e_database,
            [
                ("series", "Final Fantasy"),
                ("series", "Witcher"),
                ("character", "Final Fantasy|Tifa"),
                ("character", "Final Fantasy|Aerith"),
            ],
        )
    )
    app.get_by_role("tab", name="Figuren").click()
    expect(app.get_by_role("heading", name="Werke")).to_be_visible()
    expect(app.get_by_text("2 Werke · 3 Bilder")).to_be_visible()

    # the works' search finds a work by its characters
    app.get_by_label("Werk suchen").fill("tifa")
    app.get_by_role("button", name="Figur: Tifa").click()
    crumbs = app.get_by_role("navigation", name="Brotkrumen")
    expect(crumbs).to_contain_text("Final Fantasy")
    expect(app.get_by_role("button", name="Menü zu Aerith")).to_be_visible()
    # Esc goes back to the works
    app.keyboard.press("Escape")
    expect(app.get_by_role("heading", name="Werke")).to_be_visible()
    app.get_by_role("button", name="2 Figuren").click()

    # a click on a character opens the catalog with it in the name field
    tifa = app.get_by_role("listitem").filter(has=app.get_by_role("button", name="Menü zu Tifa"))
    tifa.get_by_role("button", name=re.compile("^Tifa")).first.click()
    expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    expect(app.get_by_role("button", name="Tifa entfernen")).to_be_visible()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))

    # the field proposes characters with their work: any of them ...
    field = app.get_by_role("combobox", name="Name suchen")
    field.fill("aer")
    expect(app.get_by_role("option", name=re.compile("Aerith · Final Fantasy"))).to_be_visible()
    field.press("Enter")
    expect(_count(app)).to_have_text(re.compile(r"^2 Bilder"))
    # ... and with an artist only those of both
    field.fill("ann")
    field.press("Enter")
    expect(app.get_by_role("button", name="Artist Ann entfernen")).to_be_visible()
    expect(_count(app)).to_have_text(re.compile(r"^1 Bild"))
