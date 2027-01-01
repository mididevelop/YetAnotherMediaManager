"""Folders in the browser: folder view, import, file checks, watched folders, file manager."""

import io
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, expect

from tests.e2e.dialogs import answer
from tests.e2e.viewer.support import (
    admin_entry,
    count_line,
    filter_menu,
    open_menu,
)
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar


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


def test_check_marks_missing_files(app: Page, media_root: Path) -> None:
    beach2 = media_root / "a" / "beach2.png"
    hidden = beach2.with_name("beach2.moved")
    beach2.rename(hidden)
    try:
        admin_entry(app, "🖼 Prüfen & Vorschaubilder")
        missing = app.get_by_role("button", name="1 Bild fehlt")
        expect(missing).to_be_visible()
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))  # hidden by default
        expect(app.get_by_role("link", name="(Liste)")).to_have_attribute(
            "href", "/api/catalog/missing.txt"
        )

        missing.click()  # switches the filter to "nur fehlende"
        states = filter_menu(app, "Datei").get_by_role("group", name="Fehlende Dateien")
        expect(states.get_by_role("button", name="nur")).to_have_attribute("aria-pressed", "true")
        app.keyboard.press("Escape")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_text("Datei fehlt")).to_be_visible()
    finally:
        hidden.rename(beach2)


def test_check_flags_damaged_files(app: Page, media_root: Path) -> None:
    city = media_root / "b" / "city.png"
    intact = city.read_bytes()
    city.write_bytes(b"kaputt")
    try:
        admin_entry(app, "🖼 Prüfen & Vorschaubilder")
        damaged = app.get_by_role("button", name="1 beschädigt")
        expect(damaged).to_be_visible()
        tile = app.locator("main figure", has_text="city.png")
        expect(tile).to_contain_text("Datei nicht lesbar")

        damaged.click()  # filters the damaged images
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("button", name="⚠ nur beschädigte ✕")).to_be_visible()
        tile.get_by_role("button").first.click()
        expect(app.get_by_role("dialog").get_by_role("alert")).to_contain_text("Datei nicht lesbar")
        app.keyboard.press("Escape")

        # a replaced file loses the mark with the next check
        city.write_bytes(intact)
        admin_entry(app, "🖼 Prüfen & Vorschaubilder")
        expect(damaged).to_have_count(0)
    finally:
        city.write_bytes(intact)


def test_unreachable_folder_is_named(app: Page, media_root: Path) -> None:
    folder = media_root / "a"
    hidden = media_root / "a.moved"  # like a folder that is not mounted
    folder.rename(hidden)
    try:
        expect(app.get_by_role("alert")).to_have_count(0)
        admin_entry(app, "🖼 Prüfen & Vorschaubilder")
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
        admin_entry(app, "🖼 Prüfen & Vorschaubilder")
        expect(app.get_by_role("button", name="1 Bild fehlt")).to_be_visible()
        app.get_by_role("button", name="(entfernen …)").click()
        message = answer(app)
        assert "1 fehlende Bilder aus dem Katalog entfernen?" in message
        done = app.get_by_role("status").filter(has_text="aus dem Katalog entfernt")
        expect(done).to_be_visible()
        expect(app.get_by_role("button", name="1 Bild fehlt")).to_have_count(0)
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))

        # rate in the lightbox with the keyboard (darktable keys)
        app.get_by_role("img", name="fresh.png").click()
        app.keyboard.press("4")
        expect(app.get_by_role("dialog").get_by_label("4 von 5 Sternen")).to_be_visible()
        app.keyboard.press("Escape")

        # label + export via the selection bar
        app.get_by_role("checkbox", name="fresh.png auswählen").click()
        app.get_by_role("button", name="Lila setzen").click()
        expect(app.get_by_role("button", name="Lila entfernen")).to_be_visible()
        open_menu(app, "Dateien")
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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))
        panel = app.get_by_role("region", name="Überwachte Ordner")
        expect(panel).to_contain_text("wach")
        image("second.png")
        panel.get_by_role("button", name="↻ Jetzt prüfen").click()
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))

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
        expect(count_line(app)).to_have_text(re.compile(r"^4 Bilder"))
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
        app.context.grant_permissions(["clipboard-read", "clipboard-write"])
        files_menu.get_by_role("button", name="⧉ Pfade kopieren").click()
        expect(files_menu).to_have_count(0)  # it says so, then closes
        copied = app.evaluate("navigator.clipboard.readText()")
        assert sorted(copied.splitlines()) == [str(folder / "k1.png"), str(folder / "k2.png")]
        main.get_by_role("img", name="k1.png").click(button="right")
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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))
        assert sorted(p.name for p in (shelf / "01_x").iterdir()) == ["old.png", "z1.png", "z2.png"]
        assert [p.name for p in (hot / "_importiert").iterdir()] == ["plain.zip"]
        panel.get_by_role("button", name=f"{hot} nicht mehr überwachen").click()
        answer(app)
    finally:
        shutil.rmtree(shelf, ignore_errors=True)


def test_folder_names_images_the_filter_hides(app: Page, media_root: Path) -> None:
    # folder a: beach1 (3 stars) and beach2 (1 star)
    folders = app.get_by_role("region", name="Katalog-Ordner")
    folders.get_by_title(str(media_root / "a"), exact=True).click()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_text(re.compile("durch den Filter ausgeblendet"))).to_be_hidden()

    # the start filter "genau 0 Sterne" hides both rated images of the folder
    app.get_by_label("Vergleich der Sterne").select_option("eq")
    expect(count_line(app)).to_have_text(re.compile(r"^0 Bilder"))
    expect(count_line(app)).to_contain_text("2 von 2 im Ordner durch den Filter ausgeblendet")
    app.get_by_role("button", name="alle zeigen").click()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))

        folders = app.get_by_role("region", name="Katalog-Ordner")
        folders.get_by_title(str(folder), exact=True).click()
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^5 Bilder"))

        folders = app.get_by_role("region", name="Katalog-Ordner")
        folders.get_by_title(str(folder), exact=True).click()
        app.get_by_role("button", name="📁 weg ▾").click()
        app.get_by_role("menuitem", name=re.compile("Ordner aus Katalog entfernen")).click()
        assert "2 Katalogbilder (mit Unterordnern) aus dem Katalog entfernen?" in answer(app)
        note = app.get_by_role("status", name="Ordner")
        expect(note).to_contain_text("Aus dem Katalog entfernt: weg · 2 Katalogbilder")
        expect(app.get_by_role("button", name="📁 weg ▾")).to_have_count(0)
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
        assert (folder / "one.png").is_file() and (folder / "sub" / "two.png").is_file()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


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

        admin_entry(app, "↶ Verlauf …")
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


def test_folder_menu_of_the_catalog_tree(app: Page, media_root: Path) -> None:
    folders = app.get_by_role("region", name="Katalog-Ordner")
    row = folders.locator(f'[data-folder="{media_root / "b"}"]')
    expect(row).to_be_visible()
    row.click(button="right")
    menu = app.get_by_role("group", name="Aktionen für den Ordner")
    menu.get_by_role("button", name="Nur diesen Ordner zeigen").click()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))

    row.click(button="right")
    menu.get_by_role("button", name="▤ Ordner als Serie").click()
    answer(app)
    expect(folders.get_by_role("status")).to_contain_text("Keine Serie angelegt")

    # renaming runs in the folder view
    row.click(button="right")
    menu.get_by_role("button", name="✎ Umbenennen …").click()
    expect(app.get_by_role("tab", name="Ordner")).to_have_attribute("aria-selected", "true")
    assert "Ordner umbenennen" in answer(app, accept=False)
