"""Positions in the browser (spec: gps): set by hand, shown, taken back, on the map."""

import re

from playwright.sync_api import Page, Route, expect

from tests.e2e.conftest import LiveServer
from tests.e2e.viewer.support import open_menu, set_kind
from yamm.shared.catalog_profile import CatalogKind

#: a transparent 1×1 PNG: the tests never ask the real tile server
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082"
)


def _no_tiles(app: Page) -> None:
    def tile(route: Route) -> None:
        route.fulfill(status=200, content_type="image/png", body=_PNG)

    app.route(re.compile(r"https://tile\.openstreetmap\.org/.*"), tile)


def test_set_show_undo_and_map_a_position(app: Page) -> None:
    _no_tiles(app)
    app.get_by_role("checkbox", name="city.png auswählen").click()
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="📍 Ort …").click()
    dialog = app.get_by_role("dialog", name="Ort setzen")
    expect(dialog.get_by_role("application", name="Karte: Ort wählen")).to_be_visible()
    expect(dialog.get_by_role("button", name="Ort setzen")).to_be_disabled()
    dialog.get_by_label("Koordinaten oder Karten-Link").fill("irgendwo")
    dialog.get_by_role("button", name="Übernehmen").click()
    expect(dialog).to_contain_text("keine Koordinaten erkannt")
    dialog.get_by_label("Koordinaten oder Karten-Link").fill("48°8'13.2\"N 11°34'30\"E")
    dialog.get_by_role("button", name="Übernehmen").click()
    expect(dialog).to_contain_text("48,13700° N · 11,57500° O")
    dialog.get_by_role("button", name="Ort setzen").click()
    expect(dialog).to_have_count(0)

    app.get_by_role("button", name="Auswahl aufheben").click()
    app.get_by_role("img", name="city.png").click()
    lightbox = app.get_by_role("dialog").first
    place = lightbox.get_by_label("Aufnahmeort")
    expect(place).to_contain_text("48,13700° N · 11,57500° O")
    expect(place).to_contain_text("von Hand")
    expect(place.get_by_role("link", name="Auf OpenStreetMap ↗")).to_have_attribute(
        "href", re.compile(r"mlat=48\.137000&mlon=11\.575000")
    )
    app.keyboard.press("Escape")

    # the map shows it; "im Ausschnitt" opens it in the catalog
    app.get_by_role("tab", name="Karte").click()
    expect(app.get_by_role("application", name="Karte der Aufnahmeorte")).to_be_visible()
    expect(app.get_by_role("status").filter(has_text="mit Ort")).to_contain_text(
        "1 Bild des Filters mit Ort"
    )
    app.get_by_role("button", name="Im Ausschnitt im Katalog zeigen").click()
    expect(app.get_by_role("tab", name="Katalog")).to_have_attribute("aria-selected", "true")
    expect(app.locator("main figure")).to_have_count(1)
    expect(app.locator("main figure")).to_contain_text("city.png")


def test_undo_a_position_from_the_notice(app: Page) -> None:
    _no_tiles(app)
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    open_menu(app, "Bearbeiten")
    app.get_by_role("button", name="📍 Ort …").click()
    dialog = app.get_by_role("dialog", name="Ort setzen")
    dialog.get_by_label("Koordinaten oder Karten-Link").fill("-33.86, 151.2")
    dialog.get_by_role("button", name="Übernehmen").click()
    dialog.get_by_role("button", name="Ort setzen").click()
    app.get_by_role("status").get_by_role("button", name="↶ Rückgängig").click()
    expect(app.get_by_role("status")).to_contain_text("Rückgängig: 1 Bild zurückgesetzt.")
    app.get_by_role("tab", name="Karte").click()
    expect(app.get_by_role("status").filter(has_text="mit Ort")).to_contain_text(
        "0 Bilder des Filters mit Ort"
    )


def test_other_catalog_types_hide_the_map(app: Page, server: LiveServer) -> None:
    set_kind(app, server, CatalogKind.GENERATIVE)
    try:
        expect(app.get_by_role("tab", name="Katalog")).to_be_visible()
        expect(app.get_by_role("tab", name="Karte")).to_have_count(0)
        app.get_by_role("checkbox", name="city.png auswählen").click()
        open_menu(app, "Bearbeiten")
        expect(app.get_by_role("button", name="📍 Ort …")).to_have_count(0)
    finally:
        set_kind(app, server, CatalogKind.MIXED)
