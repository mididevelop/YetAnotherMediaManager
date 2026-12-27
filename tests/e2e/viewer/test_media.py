"""Media in the browser: upscaling, videos, RAW pairs, GIF joining, videos from images."""

import re
import shutil
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, expect

from tests.e2e.conftest import LiveServer
from tests.e2e.dialogs import answer
from tests.e2e.viewer.support import (
    count_line,
    more_filters,
    open_menu,
    set_kind,
)
from tests.gifs import cut_gifs
from tests.raw import make_dng, require_raw
from tests.video import make_video
from yamm.shared.catalog_profile import CatalogKind


def test_upscale_switches_the_image_and_restores_it(app: Page, media_root: Path) -> None:
    folder = media_root / "a"
    try:
        app.get_by_role("checkbox", name="beach1.png auswählen").click()
        open_menu(app, "Dateien")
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
        open_menu(app, "Dateien")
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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))
        more_filters(app)
        app.get_by_label("Art der Dateien").select_option("convert")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))
        expect(app.get_by_title(re.compile("^Video – nicht jeder Browser"))).to_have_text("⟳ 0:02")
        app.get_by_label("Art der Dateien").select_option("video")
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    finally:
        for file in clips.iterdir():
            file.unlink()
        clips.rmdir()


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
        open_menu(app, "Dateien")
        bar = app.get_by_role("region", name="Auswahl")
        expect(bar.get_by_role("button", name=re.compile("hochskalieren"))).to_have_count(0)
        expect(bar.get_by_role("button", name="⤢ Hochskalieren")).to_have_count(0)
        menu = app.get_by_role("group", name="Aktionen für die Auswahl")
        app.get_by_role("img", name="tiny.mp4").click(button="right")
        expect(menu).to_contain_text("tiny.mp4")
        expect(menu.get_by_role("button", name=re.compile("hochskalieren", re.I))).to_have_count(0)
        app.keyboard.press("Escape")

        # the context menu leads to "Dateien", which shows the progress
        set_kind(app, server, CatalogKind.DIGITAL_ART)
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
        set_kind(app, server, CatalogKind.MIXED)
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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))
        expect(app.get_by_title(re.compile("^Kamera-RAW mit JPEG: IMG_1.DNG"))).to_have_text(
            "RAW+JPG"
        )
        expect(app.get_by_title(re.compile("^Kamera-RAW: IMG_2.DNG"))).to_have_text("RAW")
        more_filters(app)
        app.get_by_label("Art der Dateien").select_option("raw")
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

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
        expect(count_line(app)).to_have_text(re.compile(r"^6 Bilder"))
        expect(app.get_by_title(re.compile("^Kamera-RAW: IMG_1.DNG"))).to_have_text("RAW")
        app.get_by_role("checkbox", name="IMG_1.DNG auswählen").click()
        app.get_by_role("checkbox", name="IMG_1.JPG auswählen").click()
        open_menu(app, "Ordnen")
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
        expect(count_line(app)).to_have_text(re.compile(r"^6 Bilder"))

        # selected out of order; one image alone does not offer the join
        for name in ("part2.gif", "part0.gif", "part1.gif"):
            app.get_by_role("checkbox", name=f"{name} auswählen").click()
        open_menu(app, "Dateien")
        app.get_by_role("button", name="⧉ GIFs zusammenführen").click()
        dialog = app.get_by_role("dialog", name="GIFs zusammenführen")
        # Esc closes the dialog only: the grid keys are off, the selection stays
        expect(dialog.get_by_role("list", name="Reihenfolge")).to_be_visible()
        app.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(app.get_by_text("3 ausgewählt")).to_be_visible()
        open_menu(app, "Dateien")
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
        expect(count_line(app)).to_have_text(re.compile(r"^7 Bilder"))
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
        open_menu(app, "Dateien")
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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))

        # the selection stays; the dialog remembers its settings (4 fps, 3×, ping-pong)
        app.get_by_role("checkbox", name="city.png auswählen").click()
        open_menu(app, "Dateien")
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
        open_menu(app, "Dateien")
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
        open_menu(app, "Dateien")
        app.get_by_role("button", name="🎞 Video erstellen…").click()
        expect(dialog.get_by_label("Reihenfolge")).to_have_value("name")
    finally:
        target.unlink(missing_ok=True)


def test_a_series_offers_a_video_of_its_images(app: Page) -> None:
    for name in ("beach1.png", "city.png"):
        app.get_by_role("checkbox", name=f"{name} auswählen").click()
    open_menu(app, "Ordnen")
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
    # short times, typed key by key: the "0" on the way must not be replaced
    seconds = dialog.get_by_label("Sekunden pro Bild")
    seconds.press("ControlOrMeta+a")
    seconds.press_sequentially("0.3")
    expect(seconds).to_have_value("0.3")
    expect(result).to_have_text("2 Bilder → 6 Frames · 0,6 s")
    dialog.get_by_label("Übergang").select_option("fade")
    expect(dialog).to_contain_text("gekürzt auf 0,1 s")
    expect(result).to_have_text("2 Bilder → 18 Frames · 0,6 s")
    seconds.fill("0.1")
    expect(dialog).to_contain_text("zu kurz zum Überblenden")
    expect(result).to_have_text("2 Bilder → 2 Frames · 0,2 s")
    # flowing order: images without image vectors come last, the dialog says so
    dialog.get_by_label("Reihenfolge").select_option("flow")
    expect(dialog).to_contain_text("2 Bilder sind noch nicht analysiert")
    app.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
