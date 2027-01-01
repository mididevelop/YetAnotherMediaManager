"""Shared data and helpers of the viewer's browser tests."""

import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Locator, Page, expect
from sqlalchemy import delete, insert, text
from sqlalchemy.exc import DBAPIError

from tests.e2e.conftest import LiveServer
from yamm.apps.darktable_manager.models import CameraData, DtImage, DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData, import_darktable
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


LINKS = [ImageTag(1, 1), ImageTag(1, 2), ImageTag(2, 1), ImageTag(3, 3)]


def filter_menu(app: Page, name: str) -> Locator:
    """Open the menu ``name`` of the filter bar ("Prompt", "Datei", "Aufnahme")."""
    toggle = app.locator("header button[aria-haspopup]").filter(
        has_text=re.compile(rf"^{name}\s*\d*[▾▴]$")
    )
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
    return app.get_by_role("group", name=f"Filter {name}")


def choose(app: Page, menu: str, group: str, option: str) -> None:
    """Choose ``option`` of ``group`` in a menu of the filter bar, then close the menu."""
    choices = filter_menu(app, menu).get_by_role("group", name=group, exact=True)
    button = choices.get_by_role("button", name=option, exact=True)
    button.click()
    expect(button).to_have_attribute("aria-pressed", "true")
    app.keyboard.press("Escape")


def choose_media(app: Page, media: str) -> None:
    """Filter by the kind of file in the menu "Datei", then close the menu."""
    filter_menu(app, "Datei").get_by_label("Art der Dateien").select_option(media)
    app.keyboard.press("Escape")


def search_in(app: Page, scope: str) -> None:
    """Choose what the text field of the filter bar searches ("Bildinhalt", …)."""
    app.get_by_label("Suchen in").select_option(label=scope)


def open_menu(app: Page, name: str) -> None:
    """Open the menu ``name`` of the selection bar ("Bearbeiten", "Ordnen", "Dateien")."""
    bar = app.get_by_role("region", name="Auswahl")
    toggle = bar.locator("button[aria-haspopup]").filter(has_text=re.compile(f"^{name}"))
    if toggle.get_attribute("aria-expanded") == "false":
        toggle.click()


#: the buttons of the sort order in the filter bar
SORT_BUTTONS = {
    "taken_desc": "Neueste",
    "taken": "Älteste",
    "rating": "★ Beste",
    "size": "Größte",
    "name": "Name",
}


def sort_button(app: Page, order: str) -> Locator:
    """The button of ``order`` in the filter bar's sort order."""
    group = app.get_by_role("group", name="Sortierung")
    return group.get_by_role("button", name=SORT_BUTTONS[order], exact=True)


def admin_entry(app: Page, entry: str) -> None:
    """Click the entry of the ⚙ menu whose name starts with ``entry``."""
    app.get_by_role("button", name="Verwaltung").click()
    app.get_by_role("menuitem", name=re.compile("^" + re.escape(entry))).click()


def catalog_data(root: Path) -> DarktableData:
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


async def reset_catalog(db: DatabaseSettings, data: DarktableData, attempts: int = 5) -> None:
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


async def allow_folder_split(db: DatabaseSettings) -> None:
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE catalog_info SET folder_split = true, hotfolder = true")
            )
    finally:
        await engine.dispose()


def count_line(page: Page) -> Locator:
    return page.locator("main p").first


def tag_checkbox(page: Page, path: str) -> Locator:
    return page.get_by_title(path, exact=True).get_by_role("checkbox")


def set_kind(app: Page, server: LiveServer, kind: CatalogKind) -> None:
    """Give the catalog in use another type (the e2e server manages no catalogs) and reload."""
    state = server.app.state.yamm
    state.context.catalog = replace(state.context.catalog, kind=kind)
    app.reload()
    app.get_by_label("Vergleich der Sterne").select_option("ge")


def slideshow_dialog(page: Page) -> Locator:
    return page.get_by_role("dialog", name="Diashow")


async def set_embeddings(db: DatabaseSettings, vectors: dict[Path, list[float] | None]) -> None:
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
