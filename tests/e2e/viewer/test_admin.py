"""Administration in the browser: Darktable import, about, status, jobs, backups."""

import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import Page, expect

from tests.e2e.conftest import LiveServer
from tests.e2e.dialogs import answer
from yamm.backup import BackupError, BackupSettings, find_tools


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


def test_status_dialog_lists_the_checks(app: Page) -> None:
    app.get_by_role("button", name="Verwaltung").click()
    app.get_by_role("menuitem", name=re.compile("^🩺 Status")).click()
    dialog = app.get_by_role("dialog", name="Status")
    rows = dialog.get_by_role("listitem")
    expect(rows).to_have_count(14)  # with "RAW-Dateien" (mixed catalog)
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


def test_trash_dialog_deletes_old_days(app: Page, server: LiveServer) -> None:
    trash: Path = server.app.state.yamm.settings.trash_dir
    today = date.today()
    old, recent = (trash / (today - timedelta(days=n)).isoformat() for n in (40, 3))
    for day in (old, recent):
        day.mkdir()
        (day / "a.jpg").write_bytes(b"x" * 2048)
    try:
        app.get_by_role("button", name="Verwaltung").click()
        app.get_by_role("menuitem", name=re.compile("Papierkorb")).click()
        dialog = app.get_by_role("dialog", name="Papierkorb")
        days = dialog.get_by_role("list", name="Tage im Papierkorb")
        expect(days.get_by_text(old.name)).to_be_visible()
        expect(dialog.get_by_label("Automatisch endgültig löschen")).not_to_be_checked()
        expect(dialog.get_by_label("Tage", exact=True)).to_have_value("30")

        dialog.get_by_label("Tage", exact=True).fill("50")
        expect(dialog.get_by_role("button", name="Älter als 50 Tage")).to_be_disabled()
        dialog.get_by_label("Tage", exact=True).fill("30")
        button = dialog.get_by_role("button", name=re.compile("^Älter als 30 Tage löschen"))
        button.click()
        assert "1 Dateien" not in answer(app, accept=False)
        assert old.is_dir()
        button.click()
        assert "1 Datei, 2" in answer(app)
        expect(dialog.get_by_role("status")).to_contain_text("Zuletzt gelöscht: 1 Datei")
        expect(days.get_by_text(old.name)).to_have_count(0)
        assert not old.exists() and recent.is_dir()
    finally:
        for day in (old, recent):
            shutil.rmtree(day, ignore_errors=True)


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
