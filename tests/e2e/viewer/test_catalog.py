"""Catalog in the browser: tags, series, selection, filters, collections, albums, editing."""

import re
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import LiveServer
from tests.e2e.dialogs import answer
from tests.e2e.viewer.support import (
    admin_entry,
    choose,
    count_line,
    filter_menu,
    open_menu,
    slideshow_dialog,
    sort_button,
    tag_checkbox,
)


def test_catalog_lists_images_and_filters_by_several_tags(app: Page) -> None:
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    # the catalog's tags are counted over the tag tree
    expect(app.get_by_role("heading", name=re.compile(r"^Tags\s*4$"))).to_be_visible()

    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

    tag_checkbox(app, "Caribbean").check()  # Beach AND Caribbean
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach1.png")).to_be_visible()

    # a parent tag matches images tagged with its sub-tags
    tag_checkbox(app, "Beach").uncheck()
    tag_checkbox(app, "Caribbean").uncheck()
    tag_checkbox(app, "Places").check()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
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
    expect(tag_checkbox(app, "Urlaub|2025")).to_be_visible()
    expect(app.get_by_title("in YAMM angelegt")).to_have_count(2)  # Urlaub + Urlaub|2025

    app.reload()  # persisted in the database
    expect(remove).to_have_count(2)
    tag_checkbox(app, "Urlaub").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

    remove.first.click()
    expect(remove).to_have_count(1)
    expect(count_line(app)).to_have_text(
        re.compile(r"^2 Bilder")
    )  # list refreshes on filter change
    app.reload()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))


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
    expect(tag_checkbox(app, "Beach")).to_be_visible()
    expect(tag_checkbox(app, "Caribbean")).to_have_count(0)
    app.get_by_placeholder("Tags filtern …").fill("")

    # typing a synonym gives the tag
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_label("Tag hinzufügen").fill("strand")
    app.get_by_role("button", name="„Beach“ vergeben").click()
    expect(app.get_by_role("status")).to_contain_text("an 1 Bild(er) vergeben.")
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    tag_checkbox(app, "Beach").uncheck()

    # merging: Caribbean's image keeps Beach, Caribbean becomes a synonym
    _tag_action(app, "Caribbean", "In einen anderen Tag")
    into = app.get_by_label("Caribbean zusammenführen in (Tag-Pfad)")
    into.fill("beach")
    into.press("Enter")
    assert "„Caribbean“ in „Beach“ zusammenführen?" in answer(app)
    expect(tag_checkbox(app, "Caribbean")).to_have_count(0)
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
    open_menu(app, "Ordnen")
    app.get_by_role("button", name="▤ Als Serie").click()
    answer(app, "Strand")
    expect(app.get_by_role("status")).to_contain_text("Serie „Strand“ mit 2 Bildern angelegt.")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))  # one stack and the city

    # open the stack: both images in series order, the first (oldest) is the cover
    app.get_by_role("button", name="Serie Strand mit 2 Bildern öffnen").click()
    expect(app.get_by_role("status", name="Serie")).to_contain_text("Strand")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_title("Titelbild der Serie (zeigt den Stapel)")).to_have_text("★ 1/2")
    app.get_by_role("checkbox", name="beach2.png auswählen").click()
    app.get_by_role("button", name="★ Als Titelbild").click()
    expect(app.get_by_text("beach2.png ist jetzt das Titelbild.")).to_be_visible()

    # back: the stack shows the new cover; unstacked every image shows
    app.get_by_role("button", name="← Zurück").click()
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="beach1.png")).to_have_count(0)
    app.get_by_role("button", name="▤ Serien gestapelt").click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    app.get_by_role("button", name="▤ Serien einzeln").click()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

    app.get_by_role("button", name="Serie Strand mit 2 Bildern öffnen").click()
    app.get_by_role("button", name="Serie auflösen").click()
    assert "Die 2 Bilder bleiben im Katalog." in answer(app)
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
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
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))


def test_series_overview_opens_and_dissolves(app: Page) -> None:
    for name in ("beach1.png", "beach2.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    open_menu(app, "Ordnen")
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
    expect(tag_checkbox(app, "Caribbean")).to_be_visible()  # the tag itself stays
    tag_checkbox(app, "Caribbean").check()
    expect(count_line(app)).to_have_text(re.compile(r"^0 Bilder"))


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
    open_menu(app, "Dateien")
    upscale = box(bar.get_by_role("button", name="⤢ Hochskalieren"))
    item = box(bar.get_by_role("menuitem", name="Als JSON herunterladen"))
    viewport = app.viewport_size
    assert viewport is not None
    assert item["y"] + item["height"] <= viewport["height"]
    assert upscale["y"] + upscale["height"] <= menu["y"]
    app.keyboard.press("Escape")
    expect(bar.get_by_role("button", name="⤢ Hochskalieren")).to_have_count(0)


def test_sidebar_and_its_sections_fold_away(app: Page) -> None:
    sidebar = app.locator("aside")
    tags = app.get_by_role("button", name=re.compile(r"^Tags\s*\d*$"))  # with the number of tags
    expect(tag_checkbox(app, "Beach")).to_be_visible()
    tags.click()
    expect(tags).to_have_attribute("aria-expanded", "false")
    expect(tag_checkbox(app, "Beach")).to_have_count(0)
    folders = app.get_by_role("region", name="Katalog-Ordner")
    folders.get_by_role("button", name="Katalog-Ordner").click()
    expect(folders.get_by_role("button", name="Alle Ordner")).to_be_hidden()
    collections = app.get_by_role("region", name="Sammlungen")
    collections.get_by_role("button", name="Sammlungen").click()
    expect(collections.get_by_text("Noch keine")).to_have_count(0)

    app.reload()  # remembered per browser
    expect(tag_checkbox(app, "Beach")).to_have_count(0)
    tags.click()
    expect(tag_checkbox(app, "Beach")).to_be_visible()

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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))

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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))
        assert sorted(p.name for p in folder.iterdir()) == ["keep.png"]

        app.get_by_role("checkbox", name="keep.png auswählen").click()
        open_menu(app, "Dateien")
        app.get_by_role("button", name="Aus Katalog entfernen").click()
        answer(app)
        expect(app.get_by_role("status")).to_contain_text("1 Bild(er) aus dem Katalog entfernt")
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
        app.reload()
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
        assert (folder / "keep.png").is_file()
    finally:
        for file in folder.iterdir():
            file.unlink()
        folder.rmdir()


def test_date_range_filter(app: Page) -> None:
    # catalog images were taken on 2025-06-01, -02 and -03
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    filter_menu(app, "Datei")
    app.get_by_label("Datum von").fill("2025-06-02")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_label("Datum bis").fill("2025-06-02")  # both days included
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_title(re.compile(r"^Aufnahmedatum \(Darktable\)"))).to_have_count(1)
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    # reset returns to the start filter "genau 0 Sterne": every image is rated
    expect(count_line(app)).to_have_text(re.compile(r"^0 Bilder"))
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_save_apply_rename_and_delete_collections(app: Page) -> None:
    panel = app.get_by_role("region", name="Sammlungen")
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(app, "Strände")
    saved = panel.get_by_role("button", name="Strände", exact=True)
    expect(saved).to_have_class(re.compile("bg-sky-600"))  # matches the current filter

    # another filter is remembered under "Zuletzt verwendet" once it stays a moment
    tag_checkbox(app, "Beach").uncheck()
    tag_checkbox(app, "Places").check()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.wait_for_timeout(1800)
    app.get_by_role("button", name="zurücksetzen", exact=True).click()
    # reset returns to the start filter "genau 0 Sterne": every image is rated
    expect(count_line(app)).to_have_text(re.compile(r"^0 Bilder"))
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    saved.click()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(tag_checkbox(app, "Beach")).to_be_checked()

    panel.get_by_text("Zuletzt verwendet (1)").click()
    panel.get_by_role("list", name="Zuletzt verwendet").get_by_role("button", name="Places").click()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))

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
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.get_by_label("Name oder Text enthält").fill("")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    rating = app.get_by_role("group", name="Bewertung")
    rating.get_by_label("Vergleich der Sterne").select_option("eq")
    rating.get_by_title("3 Sterne").click()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    rating.get_by_label("Vergleich der Sterne").select_option("le")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    rating.get_by_label("Vergleich der Sterne").select_option("eq")
    rating.get_by_title("Sterne zurücksetzen").click()
    expect(rating.get_by_text("unbewertet")).to_be_visible()
    expect(count_line(app)).to_have_text(re.compile(r"^0 Bilder"))  # also the start filter
    rating.get_by_label("Vergleich der Sterne").select_option("ge")

    # reject city in the full-size view, then show only rejected images
    app.get_by_role("img", name="city.png").click()
    app.keyboard.press("r")
    expect(app.get_by_role("dialog")).to_contain_text("⊘ abgelehnt")
    app.keyboard.press("Escape")
    choose(app, "Datei", "Abgelehnte Bilder", "nur")
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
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
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))  # any of them
    colors.get_by_role("button", name="Farben verknüpfen").click()
    expect(colors.get_by_role("button", name="Farben verknüpfen")).to_have_text("UND")
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_role("img", name="beach1.png")).to_be_visible()


def test_lighttable_keys_and_compare_view(app: Page) -> None:
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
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
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="Kopieren", exact=True).click()
    expect(app.get_by_role("status")).to_contain_text(
        "Metadaten von beach1.png kopiert: ★3 · keine Farbe · 2 Tags"
    )
    app.get_by_role("button", name="Auswahl aufheben").click()

    app.get_by_role("checkbox", name="city.png auswählen").click()
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="Einfügen ▾").click()
    paste = app.get_by_role("dialog", name="Metadaten einfügen")
    paste.get_by_role("button", name="Auf Auswahl einfügen (Strg+V)").click()
    expect(app.get_by_role("status")).to_contain_text("auf 1 Bild(er) übertragen")
    expect(tile("city.png").get_by_label("3 von 5 Sternen")).to_be_visible()
    expect(tile("city.png")).to_contain_text("Caribbean")
    expect(tile("city.png")).to_contain_text("City")  # appended

    # replace: tags become exactly the copied ones, the rating is left out
    open_menu(app, "Bearbeiten")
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
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="Kopieren", exact=True).click()
    app.get_by_role("button", name="Auswahl aufheben").click()
    app.get_by_role("checkbox", name="city.png auswählen").click()
    open_menu(app, "Bearbeiten")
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
    admin_entry(app, "↶ Verlauf …")
    history = app.get_by_role("dialog", name="Verlauf")
    newest = history.get_by_role("list", name="Änderungen").get_by_role("listitem").first
    expect(newest).to_contain_text("Eingefügt")
    expect(newest).to_contain_text("zurückgenommen")
    expect(newest.get_by_role("button", name="↶ Rückgängig")).to_have_count(0)


def test_camera_data_and_descriptive_fields(app: Page) -> None:
    filter_menu(app, "Aufnahme")
    app.get_by_label("Kamera").select_option("ILCE-5000")
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    app.get_by_label("Kamera").select_option("")
    app.keyboard.press("Escape")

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
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="✎ Felder", exact=True).click()
    expect(fields.get_by_label("Titel")).to_have_attribute(
        "placeholder", re.compile("unterschiedlich")
    )
    fields.get_by_label("Rechte").fill("© Midi")
    fields.get_by_role("button", name="Speichern").click()
    expect(fields).to_have_count(0)
    app.get_by_role("button", name="Auswahl aufheben").click()

    app.get_by_label("Name oder Text enthält").fill("© midi")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_label("Name oder Text enthält").fill("skyline")
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))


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
    open_menu(app, "Ordnen")
    app.get_by_role("button", name="▦ Zu Album …").click()
    dialog = app.get_by_role("dialog", name="Zu Album hinzufügen")
    dialog.get_by_label("Name des neuen Albums").fill("Reise")
    dialog.get_by_role("button", name="Anlegen").click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_text("2 Bilder zum Album „Reise“ hinzugefügt.")).to_be_visible()

    # more images go to the end, the ones it has stay where they are
    for name in ("beach1.png", "beach2.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    open_menu(app, "Ordnen")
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
    sort_button(app, "name").click()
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
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Album").click()
    answer(app, "Leer")
    expect(app.get_by_text("Das Album ist noch leer.")).to_be_visible()
    app.get_by_role("button", name="▦ Album: Leer ✕").click()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))  # the filter from before
    expect(tag_checkbox(app, "Beach")).to_be_checked()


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
    show = slideshow_dialog(app)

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
    open_menu(app, "Ordnen")
    app.get_by_role("button", name="≠ Varianten").click()
    badge = app.get_by_role("button", name="city.png: Variante in einer Gruppe mit 2 Bildern")
    expect(badge).to_be_visible()

    choose(app, "Prompt", "Varianten", "nur Varianten")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_role("img", name="beach2.png")).to_have_count(0)
    choose(app, "Prompt", "Varianten", "egal")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    # the badge shows its group whatever the filter; ✕ brings the filter back
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    app.get_by_role("button", name="beach1.png: Variante in einer Gruppe mit 2 Bildern").click()
    expect(app.get_by_role("img", name="city.png")).to_be_visible()
    expect(app.get_by_role("img", name="beach2.png")).to_have_count(0)
    app.get_by_role("button", name=re.compile(r"^≠ Variantengruppe \d+ ✕$")).click()
    expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)


def test_large_files_are_found_by_order_and_filter(
    app: Page, server: LiveServer, media_root: Path
) -> None:
    names = ("beach1.png", "beach2.png", "city.png")
    paths = {name: next(media_root.rglob(name)) for name in names}
    before = {name: path.read_bytes() for name, path in paths.items()}
    try:
        paths["beach2.png"].write_bytes(before["beach2.png"] + b"\0" * 3 * 1024**2)
        # the check notices what changed outside YAMM
        url = f"{server.url}/api/catalog/maintenance"
        assert app.request.post(url, data={"thumbnails": False}).ok
        deadline = time.monotonic() + 15
        while app.request.get(url).json()["status"] in {"queued", "running"}:
            assert time.monotonic() < deadline, "the check does not end"
            app.wait_for_timeout(100)
        app.reload()
        expect(app.get_by_label("Gesamtgröße")).to_have_text("3 MB")

        sort_button(app, "size").click()
        expect(
            app.get_by_role("checkbox", name=re.compile("auswählen$")).first
        ).to_have_accessible_name("beach2.png auswählen")
        filter_menu(app, "Datei")
        low = app.get_by_label("Dateigröße von")
        low.fill("1")  # megabytes
        low.press("Enter")
        expect(low).to_have_value("1 MB")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        low.fill("viel")  # not a size: the old bound stays
        low.press("Enter")
        expect(low).to_have_value("1 MB")
        low.fill("")
        low.press("Enter")
        high = app.get_by_label("Dateigröße bis")
        high.fill("500 kb")
        high.press("Enter")
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
        high.fill("")
        high.press("Enter")
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    finally:
        for name, path in paths.items():
            path.write_bytes(before[name])


def test_copy_the_path_of_a_selected_image(app: Page, media_root: Path) -> None:
    app.context.grant_permissions(["clipboard-read", "clipboard-write"])
    city = str(media_root / "b" / "city.png")
    clipboard = "navigator.clipboard.readText()"

    menu = app.get_by_role("group", name="Aktionen für die Auswahl")
    app.get_by_role("img", name="city.png").click(button="right")
    menu.get_by_role("button", name="⧉ Pfad kopieren").click()
    expect(menu.get_by_role("button", name="✓ kopiert")).to_be_visible()
    expect(menu).to_have_count(0)
    assert app.evaluate(clipboard) == city
    # only files on a Windows drive have a Windows path
    open_menu(app, "Dateien")
    files = app.get_by_role("group", name="Dateien", exact=True)
    expect(files.get_by_role("button", name=re.compile("Windows-Pfad"))).to_have_count(0)

    # the selection bar: several paths, one per line
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    open_menu(app, "Dateien")
    files.get_by_role("button", name="⧉ Pfade kopieren").click()
    expect(files).to_be_hidden()
    beach = str(media_root / "a" / "beach1.png")
    assert sorted(app.evaluate(clipboard).splitlines()) == [beach, city]

    app.get_by_role("img", name="beach1.png").click()
    app.get_by_role("dialog").get_by_role("button", name="⧉ Pfad kopieren").click()
    expect(app.get_by_role("dialog").get_by_role("button", name="✓ kopiert")).to_be_visible()
    assert app.evaluate(clipboard) == beach
