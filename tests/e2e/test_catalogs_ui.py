"""Catalogs in the browser: create with tags, switch, file protection, other tabs, delete.

Own databases: the default catalog ``yamm_cat_e2e`` and ``yamm_cat_e2e_*_e2e``.
"""

import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect
from sqlalchemy import make_url, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.db import recreate_database, run_async, with_database
from tests.e2e.conftest import LiveServer, require_frontend
from tests.e2e.dialogs import answer
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tagging import ensure_tags
from yamm.apps.upscaler import UpscalerSettings
from yamm.backup import BackupError, BackupOptions, BackupSettings, find_tools
from yamm.shared.catalogs import CatalogManager, CatalogSettings
from yamm.shared.database import DatabaseSettings, create_engine

DEFAULT_DB = "yamm_cat_e2e"
TEST_DB = f"{DEFAULT_DB}_test_e2e"


async def _drop_siblings(url: str) -> None:
    admin = create_async_engine(
        make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as conn:
            names = (
                await conn.execute(
                    text("SELECT datname FROM pg_database WHERE datname LIKE :p"),
                    {"p": f"{DEFAULT_DB}\\_%\\_e2e"},
                )
            ).scalars()
            for name in list(names):
                await conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()


async def _seed(db: DatabaseSettings) -> None:
    engine = create_engine(db)
    try:
        async with AsyncSession(engine) as session:
            await ensure_tags(session, ["Orte|Berlin", "Personen|Anna"])
            await session.commit()
    finally:
        await engine.dispose()


async def _tag_paths(db: DatabaseSettings) -> list[str]:
    engine = create_engine(db)
    try:
        async with AsyncSession(engine) as session:
            return sorted(await session.scalars(select(CatalogTag.path)))
    finally:
        await engine.dispose()


@pytest.fixture
def catalogs(e2e_database: DatabaseSettings, tmp_path: Path) -> Iterator[CatalogSettings]:
    url = with_database(e2e_database.url, DEFAULT_DB)
    run_async(_drop_siblings(url))
    base = run_async(recreate_database(url))
    run_async(_seed(base))
    yield CatalogSettings(base, state_file=tmp_path / "catalog.json", suffix="_e2e")
    run_async(_drop_siblings(url))


@pytest.fixture
def server(
    catalogs: CatalogSettings, tmp_path: Path, live_server: Callable[..., LiveServer]
) -> Iterator[LiveServer]:
    require_frontend(FRONTEND_DIST)
    settings = ThumbnailViewerSettings(
        roots=(tmp_path,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
        database=catalogs.settings_for(DEFAULT_DB),
        catalogs=catalogs,
        upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        # the safety backup before deleting goes to tmp_path, never to var/backups
        backup=BackupSettings(
            defaults=BackupOptions(directory=tmp_path / "backups", interval_hours=0),
            state_file=tmp_path / "backup.json",
        ),
    )
    server = live_server(create_app(settings))
    yield server
    server.stop()  # frees the catalogs (instance lock) before they are dropped


def test_create_switch_protect_and_delete(
    page: Page, server: LiveServer, catalogs: CatalogSettings, tmp_path: Path
) -> None:
    page.goto(server.url)
    switcher = page.get_by_role("button", name="Katalog wechseln")
    expect(switcher).to_contain_text("Standard")

    # new catalog "Test" with file protection and the tags of Standard except "Personen"
    switcher.click()
    page.get_by_role("menuitem", name="＋ Neuer Katalog …").click()
    form = page.get_by_role("form", name="Neuer Katalog")
    form.get_by_label("Name des neuen Katalogs").fill("Test")
    form.get_by_label("Tags übernehmen von").select_option(DEFAULT_DB)
    form.get_by_text("🔒 Dateischutz").click()
    kinds = form.get_by_role("group", name="Katalogtyp")
    expect(kinds.get_by_role("button", name="Gemischt")).to_have_attribute("aria-pressed", "true")
    kinds.get_by_role("button", name="KI-Bilder").click()
    form.get_by_role("button", name="Anlegen").click()

    transfer = page.get_by_role("dialog", name="Tags übernehmen")
    expect(transfer.get_by_label("Personen|Anna")).to_be_checked()
    transfer.get_by_label("Personen", exact=True).uncheck()  # takes "Anna" along
    expect(transfer.get_by_label("Personen|Anna")).not_to_be_checked()
    transfer.get_by_role("button", name="2 Tags übernehmen").click()

    # then switched (the page reloads into the new catalog)
    expect(switcher).to_contain_text("Test")
    expect(switcher).to_contain_text("🔒")
    expect(switcher.get_by_label("Katalogtyp KI-Bilder")).to_be_visible()
    assert run_async(_tag_paths(catalogs.settings_for(TEST_DB))) == ["Orte", "Orte|Berlin"]
    assert run_async(CatalogManager(catalogs).find(TEST_DB)).kind == "generative"
    assert catalogs.active() == TEST_DB

    # file protection: no XMP export (the catalog's export sits in the ⚙ menu)
    page.get_by_role("button", name="Verwaltung").click()
    expect(page.get_by_role("menuitem", name="XMP-Dateien schreiben")).to_be_disabled()
    page.keyboard.press("Escape")

    # a second tab notices a switch made in the first one and reloads
    other = page.context.new_page()
    other.goto(server.url)
    expect(other.get_by_role("button", name="Katalog wechseln")).to_contain_text("Test")
    page.bring_to_front()
    switcher.click()
    page.get_by_role("menuitem", name="Standard").click()
    expect(switcher).to_contain_text("Standard")
    other.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(other.get_by_role("button", name="Katalog wechseln")).to_contain_text("Standard")
    other.close()

    # folder splitting is an option of each catalog
    switcher.click()
    page.get_by_role("menuitem", name="Kataloge verwalten …").click()
    dialog = page.get_by_role("dialog", name="Kataloge")
    dialog.get_by_role("button", name="Katalog Standard").click()
    row = dialog.get_by_role("region", name="Einstellungen Standard")
    row.get_by_role("tab", name="Ordner").click()
    split = row.get_by_label("⇶ Ordner aufteilen")
    expect(split).not_to_be_checked()
    split.click()  # controlled: ticked once the server saved it
    expect(split).to_be_checked()
    assert run_async(CatalogManager(catalogs).find(DEFAULT_DB)).folder_split
    row.get_by_label("📥 Hotfolder").click()
    expect(row.get_by_label("📥 Hotfolder")).to_be_checked()
    row.get_by_label("Bilder je Ordner").fill("1000")
    row.get_by_label("Bilder je Ordner").press("Enter")
    expect(row.get_by_label("Bilder je Ordner")).to_have_value("1000")
    for _ in range(50):
        standard = run_async(CatalogManager(catalogs).find(DEFAULT_DB))
        if standard.folder_limit == 1000:
            break
        page.wait_for_timeout(100)
    assert standard.hotfolder and standard.folder_limit == 1000

    # database maintenance: a schedule per catalog, and a run on demand
    row.get_by_role("tab", name="Wartung").click()
    row.get_by_label("Wartung alle … Tage").fill("3")
    row.get_by_label("Wartung alle … Tage").press("Enter")
    row.get_by_label("Wartung ab Uhrzeit").select_option("4")
    expect(row.get_by_label("Wartung ab Uhrzeit")).to_have_value("4")
    dialog.get_by_role("button", name="Katalog Test").click()
    test_row = dialog.get_by_role("region", name="Einstellungen Test")
    test_row.get_by_role("button", name="Jetzt warten").click()
    expect(test_row.get_by_text("läuft (⟳ Jobs)")).to_be_visible()
    for _ in range(100):
        standard = run_async(CatalogManager(catalogs).find(DEFAULT_DB))
        test = run_async(CatalogManager(catalogs).find(TEST_DB))
        if test.maintenance_at is not None and standard.maintenance_hour == 4:
            break
        page.wait_for_timeout(100)
    assert (standard.maintenance_days, standard.maintenance_hour) == (3, 4)
    assert test.maintenance_at is not None and standard.maintenance_at is None
    page.keyboard.press("Escape")

    try:
        find_tools(BackupSettings())
    except BackupError:
        return  # deleting writes a safety backup first: needs pg_dump
    switcher.click()
    page.get_by_role("menuitem", name="Kataloge verwalten …").click()
    dialog = page.get_by_role("dialog", name="Kataloge")
    dialog.get_by_role("button", name="Katalog Test").click()
    row = dialog.get_by_role("region", name="Einstellungen Test")
    row.get_by_role("button", name="Löschen …").click()
    answer(page, "Test")
    expect(dialog.get_by_text("Katalog „Test“ gelöscht.")).to_be_visible()
    expect(dialog.get_by_role("button", name="Katalog Test")).to_have_count(0)
    assert len(list((tmp_path / "backups").glob(f"{TEST_DB}-*.dump"))) == 1


def test_folder_view_hides_folders_per_catalog(
    page: Page, server: LiveServer, catalogs: CatalogSettings, tmp_path: Path
) -> None:
    for name in ("arbeit", "privat"):
        (tmp_path / name).mkdir()
    privat = str(tmp_path / "privat")
    page.goto(server.url)
    page.get_by_role("tab", name="Ordner").click()
    picker = page.get_by_role("navigation", name="Ordner")
    picker.get_by_role("button", name="Aufklappen").first.click()
    expect(picker.get_by_title(privat, exact=True)).to_be_visible()

    picker.get_by_title(privat, exact=True).hover()
    picker.get_by_role("button", name="privat ausblenden").click()
    expect(picker.get_by_title(privat, exact=True)).to_have_count(0)
    expect(picker.get_by_title(str(tmp_path / "arbeit"), exact=True)).to_be_visible()
    assert run_async(CatalogManager(catalogs).find(DEFAULT_DB)).hidden_dirs == (privat,)

    # switched on, hidden folders show dimmed and can be shown again
    picker.get_by_role("button", name="Ausgeblendete (1)").click()
    expect(picker.get_by_title(privat, exact=True)).to_be_visible()
    picker.get_by_role("button", name="Ausgeblendete (1)").click()
    expect(picker.get_by_title(privat, exact=True)).to_have_count(0)

    # the catalog dialog lists it; × shows it again
    page.get_by_role("button", name="Katalog wechseln").click()
    page.get_by_role("menuitem", name="Kataloge verwalten …").click()
    row = page.get_by_role("dialog", name="Kataloge").get_by_role(
        "region", name="Einstellungen Standard"
    )
    row.get_by_role("tab", name="Ordner").click()
    expect(row.get_by_text(privat)).to_be_visible()
    row.get_by_role("button", name=f"{privat} einblenden").click()
    expect(row.get_by_text(privat)).to_have_count(0)
    page.keyboard.press("Escape")
    expect(picker.get_by_title(privat, exact=True)).to_be_visible()
    assert run_async(CatalogManager(catalogs).find(DEFAULT_DB)).hidden_dirs == ()


async def _seed_prompt(db: DatabaseSettings) -> None:
    engine = create_engine(db)
    try:
        async with AsyncSession(engine) as session:
            session.add(
                Prompt(
                    source_path="/pics/a.json",
                    folder="/pics",
                    key="a",
                    format="canonical",
                    content_hash="0" * 40,
                    core="a fox",
                    effective="a fox",
                    effective_hash="1" * 40,
                    raw={},
                )
            )
            session.add(
                CatalogImage(
                    path="/pics/a.jpg",
                    source_path="/pics/a.jpg",
                    folder="/pics",
                    filename="a.jpg",
                    camera_model="EOS R5",
                    iso=400,
                    exposure_time=0.002,
                )
            )
            await session.commit()
    finally:
        await engine.dispose()


def test_catalog_type_in_the_dialog(
    page: Page, server: LiveServer, catalogs: CatalogSettings
) -> None:
    run_async(_seed_prompt(catalogs.settings_for(DEFAULT_DB)))
    tabs = page.get_by_role("tablist", name="Ansicht")
    shots = page.get_by_role("group", name="Filter Aufnahme")
    shot_menu = page.get_by_role("button", name=re.compile(r"^Aufnahme\s*\d*$"))
    file_menu = page.get_by_role("button", name=re.compile(r"^Datei\s*\d*$"))
    page.goto(server.url)
    # mixed: the shot filters are there; 1/250 s and slower
    shot_menu.click()
    expect(shots.get_by_label("Kamera")).to_be_visible()
    expect(shots.get_by_label("ISO von")).to_have_attribute("placeholder", "400")
    shots.get_by_label("Belichtung von").fill("1/250")
    shots.get_by_label("Belichtung von").press("Enter")
    expect(shot_menu).to_contain_text("1")  # one filter set, named by its chip
    expect(page.get_by_text("Belichtung ≥ 1/250 s")).to_be_visible()
    shots.get_by_label("Belichtung von").fill("")
    shots.get_by_label("Belichtung von").press("Enter")
    expect(shot_menu).not_to_contain_text("1")
    file_menu.click()
    raw = page.get_by_label("Art der Dateien").locator("option[value='raw']")
    expect(raw).to_have_count(1)
    tabs.get_by_role("tab", name="Prompts").click()
    page.get_by_role("button", name="Katalog wechseln").click()
    page.get_by_role("menuitem", name="Kataloge verwalten …").click()
    dialog = page.get_by_role("dialog", name="Kataloge")
    row = dialog.get_by_role("region", name="Einstellungen Standard")
    kinds = row.get_by_role("group", name="Katalogtyp")
    row.get_by_role("tab", name="Ordner").click()
    row.get_by_label("⇶ Ordner aufteilen").click()
    expect(row.get_by_label("⇶ Ordner aufteilen")).to_be_checked()

    # photography: asked once (the prompts stay stored), then the prompt tab is gone
    kinds.get_by_role("button", name="Fotografie").click()
    assert "1 Prompts" in answer(page, accept=False)
    expect(kinds.get_by_role("button", name="Gemischt")).to_have_attribute("aria-pressed", "true")
    kinds.get_by_role("button", name="Fotografie").click()
    assert "Sie bleiben gespeichert" in answer(page)
    expect(kinds.get_by_role("button", name="Fotografie")).to_have_attribute("aria-pressed", "true")
    expect(row.get_by_text("Bleibt gespeichert, wirkt in diesem Katalogtyp nicht.")).to_be_visible()
    expect(row.get_by_label("⇶ Ordner aufteilen")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Katalog Standard")).to_contain_text("◉")
    expect(tabs.get_by_role("tab", name="Prompts")).to_have_count(0)
    expect(tabs.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    standard = run_async(CatalogManager(catalogs).find(DEFAULT_DB))
    assert standard.kind == "photo" and standard.folder_split

    # generated images: no shot filters
    kinds.get_by_role("button", name="KI-Bilder").click()
    expect(kinds.get_by_role("button", name="KI-Bilder")).to_have_attribute("aria-pressed", "true")
    expect(shot_menu).to_have_count(0)
    page.keyboard.press("Escape")
    file_menu.click()
    expect(page.get_by_label("Art der Dateien")).to_be_visible()
    expect(raw).to_have_count(0)  # no camera RAW files
    page.get_by_role("button", name="Katalog wechseln").click()
    page.get_by_role("menuitem", name="Kataloge verwalten …").click()

    # mixed again: no question, the prompts and the option are back
    kinds.get_by_role("button", name="Gemischt").click()
    expect(kinds.get_by_role("button", name="Gemischt")).to_have_attribute("aria-pressed", "true")
    row.get_by_role("tab", name="Ordner").click()
    expect(row.get_by_label("⇶ Ordner aufteilen")).to_be_checked()
    expect(tabs.get_by_role("tab", name="Prompts")).to_be_visible()
    page.keyboard.press("Escape")
    shot_menu.click()
    expect(shots.get_by_label("Kamera")).to_be_visible()
