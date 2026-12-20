"""Slideshows in the browser: filter, selection, collections, order, video."""

import re
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PIL import Image
from playwright.sync_api import Locator, Page, expect

from tests.db import run_async
from tests.e2e.conftest import LiveServer
from tests.e2e.dialogs import answer
from tests.e2e.viewer.support import (
    catalog_data,
    count_line,
    more_filters,
    open_menu,
    reset_catalog,
    slideshow_dialog,
    sort_button,
    tag_checkbox,
)
from tests.video import make_video
from yamm.apps.darktable_manager.models import CameraData, DtImage
from yamm.shared.database import DatabaseSettings


def _start_filter_slideshow(page: Page) -> Locator:
    """Start the show of the toolbar (the whole filter) and return its player."""
    page.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
    show = slideshow_dialog(page)
    expect(show.get_by_role("img")).to_be_visible()
    return show


def test_slideshow_over_the_filter_and_the_selection(app: Page) -> None:
    # city is rejected, and the filter shows rejected images: no show plays it
    app.get_by_role("img", name="city.png").click()
    app.keyboard.press("r")
    expect(app.get_by_role("dialog")).to_contain_text("⊘ abgelehnt")
    app.keyboard.press("Escape")
    more_filters(app)
    app.get_by_label("Abgelehnte Bilder").select_option("show")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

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
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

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
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
    expect(app.get_by_title(re.compile("nur abgelehnte Bilder"))).to_be_disabled()


def test_slideshow_plays_more_images_than_are_loaded(
    app: Page, e2e_database: DatabaseSettings, media_root: Path
) -> None:
    folder = media_root / "many"
    folder.mkdir(exist_ok=True)
    data = catalog_data(media_root)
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
    run_async(reset_catalog(e2e_database, data))
    app.reload()
    app.get_by_label("Vergleich der Sterne").select_option("ge")
    expect(count_line(app)).to_have_text(re.compile(r"^128 Bilder"))
    expect(count_line(app)).to_have_attribute("title", "120 davon geladen")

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
    show = slideshow_dialog(app)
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
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(app, "Strände")
    tag_checkbox(app, "Beach").uncheck()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    panel.get_by_role("button", name="Strände als Diashow").click()
    show = slideshow_dialog(app)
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
    open_menu(app, "Ordnen")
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
    tag_checkbox(page, tag).check()
    expect(count_line(page)).to_have_text(re.compile(r"^2 Bilder"))
    panel.get_by_role("button", name="+ Filter speichern").click()
    answer(page, name)
    tag_checkbox(page, tag).uncheck()
    expect(count_line(page)).to_have_text(re.compile(r"^3 Bilder"))
    return panel


def _shown_seconds(page: Page) -> Locator:
    """Show the controls of the running show and return its display time."""
    expect(slideshow_dialog(page).get_by_role("img")).to_be_visible()
    page.mouse.move(300, 300)
    page.mouse.move(320, 320)
    return slideshow_dialog(page).get_by_role("toolbar").get_by_label("Anzeigedauer")


def test_a_collection_keeps_its_own_slideshow_settings(app: Page, server: LiveServer) -> None:
    panel = _save_collection(app, "Beach", "Strände")
    play = panel.get_by_role("button", name="Strände als Diashow")
    dialog = app.get_by_role("dialog", name="Diashow starten")
    keep = dialog.get_by_label("Einstellungen bei dieser Sammlung speichern")
    show = slideshow_dialog(app)

    def stored() -> dict | None:
        (collection,) = app.request.get(f"{server.url}/api/catalog/collections").json()
        return collection["slideshow"]

    def stored_once(done: Callable[[dict | None], bool]) -> dict | None:
        """The collection's settings once ``done`` holds (saving runs beside the show)."""
        deadline = time.monotonic() + 5
        while not done(settings := stored()) and time.monotonic() < deadline:
            time.sleep(0.1)
        return settings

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
    settings = stored_once(lambda found: found is not None)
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
    assert stored_once(lambda found: found is None) is None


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
        show = slideshow_dialog(app)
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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))

        # an image sequence keeps its own settings
        app.get_by_role("checkbox", name="beach1.png auswählen").click()
        open_menu(app, "Dateien")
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
        more_filters(app)
        app.get_by_label("Art der Dateien").select_option("video")
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

        # at most 2 s of each 5 s video, muted; the wmv drops out of the show
        app.evaluate(settings % "{video: 'max', videoMaxSeconds: 2, transition: 'cut'}")
        app.get_by_title(re.compile("^Diashow über alle Bilder des Filters")).click()
        show = slideshow_dialog(app)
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
        sort_button(app, order).click()
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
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
    show = slideshow_dialog(app)
    expect(show.get_by_role("img")).to_be_visible()
    app.keyboard.press(" ")
    assert _shown_names(app, show, 3) == grid
    app.keyboard.press("Escape")

    # a series in its own order (the order of the series view)
    open_menu(app, "Ordnen")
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
