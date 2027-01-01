"""Names in the browser: names from folders, artists, works, letter groups."""

import re
from pathlib import Path

from playwright.sync_api import Page, expect
from sqlalchemy import select

from tests.db import run_async
from tests.e2e.conftest import LiveServer
from tests.e2e.viewer.support import (
    count_line,
    search_in,
    set_kind,
    tag_checkbox,
)
from yamm.apps.name_tagger.models import CatalogName
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.tagging import assign_tags
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory

#: tooltip of a tag a name in the path gave
NAME_SOURCE = "aus Datei- oder Ordnername"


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
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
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
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

    # closing the artist leads back to the overview
    app.get_by_role("button", name="Artist a entfernen").click()
    expect(app.get_by_role("tab", name="Artists")).to_have_attribute("aria-selected", "true")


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
    tag_checkbox(app, "artist|Bob01").check()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))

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
    search_in(app, "Artist, Werk, Figur")
    field = app.get_by_role("combobox", name="Name suchen")
    field.fill("bo")
    expect(app.get_by_role("option", name=re.compile("^the Bob"))).to_be_visible()
    field.press("Enter")
    expect(app.get_by_role("button", name="Artist the Bob entfernen")).to_be_visible()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))
    expect(field).to_have_value("")

    # a second artist: any of them (Ann with her sub-tag)
    field.fill("an")
    app.get_by_role("option", name=re.compile("^Ann")).click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    # a tag narrows the artists down (AND), whatever the tags' own match
    tag_checkbox(app, "sunny").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    tag_checkbox(app, "sunny").uncheck()

    # Backspace in the empty field takes the last artist out
    field.focus()
    field.press("Backspace")
    expect(app.get_by_role("button", name="Artist Ann entfernen")).to_have_count(0)
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))

    # catalogs without names have no field
    try:
        set_kind(app, server, CatalogKind.PHOTO)
        expect(count_line(app)).to_have_text(re.compile(r"^\d+ Bild"))
        expect(app.get_by_role("combobox", name="Name suchen")).to_have_count(0)
    finally:
        set_kind(app, server, CatalogKind.MIXED)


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
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))

    # the field proposes characters with their work: any of them ...
    search_in(app, "Artist, Werk, Figur")
    field = app.get_by_role("combobox", name="Name suchen")
    field.fill("aer")
    expect(app.get_by_role("option", name=re.compile("Aerith · Final Fantasy"))).to_be_visible()
    field.press("Enter")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    # ... and with an artist only those of both
    field.fill("ann")
    field.press("Enter")
    expect(app.get_by_role("button", name="Artist Ann entfernen")).to_be_visible()
    expect(count_line(app)).to_have_text(re.compile(r"^1 Bild"))
