"""Search in the browser: prompts, similar images, search by content, tag suggestions, topics."""

import re
from pathlib import Path

from playwright.sync_api import Page, expect
from sqlalchemy import insert, select, text

from tests.db import run_async
from tests.e2e.dialogs import answer
from tests.e2e.viewer.support import (
    FILES,
    choose,
    count_line,
    filter_menu,
    open_menu,
    search_in,
    set_embeddings,
    sort_button,
    tag_checkbox,
)
from tests.fakes import FakeEncoder
from yamm.apps.duplicate_finder.models import EMBEDDING_DIM
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory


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
        tag_checkbox(app, "Places").check()
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))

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
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
        expect(tag_checkbox(app, "Places")).not_to_be_checked()

        # back to the prompt list as it was left, then again to the images
        app.get_by_role("button", name="← Zurück zu den Prompts").click()
        expect(app.get_by_label("Prompts durchsuchen")).to_have_value("palms")
        expect(app.get_by_text("1 Prompts")).to_be_visible()
        app.get_by_role("button", name="2 Bilder zeigen").click()
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

        app.get_by_role("img", name="beach1.png").click()
        panel = app.get_by_role("region", name="Prompt")
        expect(panel).to_contain_text(text)
        expect(panel).to_contain_text("Seed 42")
        panel.get_by_role("button", name="☆").click()
        expect(panel.get_by_role("button", name="★")).to_have_attribute("aria-pressed", "true")
        app.keyboard.press("Escape")

        # full-text filter of the catalog; images without a prompt
        chip.click()
        search_in(app, "Prompt")
        app.get_by_label("Prompt enthält").fill("palm")
        expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
        app.get_by_label("Prompt enthält").fill("")
        choose(app, "Prompt", "Prompt vorhanden", "ohne")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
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
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        chip = app.get_by_role("button", name=re.compile(r"🎛 flux"))
        expect(chip).to_be_visible()
        chip.click()

        # the section "Generator" of the menu "Prompt": model and CFG range
        group = filter_menu(app, "Prompt").get_by_role("group", name="Generator")
        group.get_by_label("Modell").select_option("sdxl")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach1.png")).to_be_visible()
        group.get_by_label("Modell").select_option("")
        group.get_by_label("CFG bis").fill("4")
        group.get_by_label("CFG bis").press("Enter")
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        # the set range is a chip
        expect(app.get_by_role("button", name=re.compile(r"CFG ≤ 4"))).to_be_visible()
    finally:
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)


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
    run_async(set_embeddings(e2e_database, vectors))
    try:
        app.get_by_role("img", name="beach1.png").click()
        app.get_by_role("button", name="≈ Ähnliche Bilder").click()
        expect(app.get_by_role("button", name="≈ Ähnlich zu beach1.png ✕")).to_be_visible()
        expect(count_line(app)).to_have_text(re.compile(r"^1 Bilder"))
        expect(app.get_by_role("img", name="beach2.png")).to_be_visible()
        expect(app.get_by_text("≈ 96 %")).to_be_visible()

        # a stricter threshold leaves nothing
        app.get_by_label("Mindest-Ähnlichkeit").fill("0.5")
        expect(app.get_by_text("Keine ähnlichen Bilder")).to_be_visible()
        app.get_by_role("button", name="≈ Ähnlich zu beach1.png ✕").click()
        expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

        # not analysed: hint with a button that presets the scan in the duplicates tab
        app.get_by_role("checkbox", name="city.png auswählen").click()
        app.get_by_role("button", name="≈ Ähnliche", exact=True).click()
        expect(app.get_by_role("status")).to_contain_text("wurde noch nicht analysiert")
        app.get_by_role("button", name="Ordner auf Duplikate scannen →").click()
        expect(app.get_by_role("tab", name="Duplikate")).to_have_attribute("aria-selected", "true")
        expect(app.get_by_label("Gewählte Bilder")).to_have_text(f"📁 {city.parent.name}")

        # the tab takes over the folder chosen in the catalog
        app.get_by_role("tab", name="Katalog").click()
        folders = app.get_by_role("region", name="Katalog-Ordner")
        folders.get_by_title(str(beach1.parent), exact=True).click()
        app.get_by_role("tab", name="Duplikate").click()
        expect(app.get_by_label("Gewählte Bilder")).to_have_text(f"📁 {beach1.parent.name}")
    finally:
        run_async(set_embeddings(e2e_database, dict.fromkeys(vectors)))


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

    search_in(app, "Bildinhalt")
    content = app.get_by_label("Bildinhalt")
    content.fill("blue")
    expect(app.get_by_role("status")).to_contain_text("Inhalt „blue“")
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    tiles = app.locator("main ul > li")
    expect(tiles.first.get_by_role("img", name="city.png")).to_be_visible()  # nearest first
    expect(sort_button(app, "taken_desc")).to_be_disabled()

    # the other filters still apply
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)

    content.fill("")
    expect(sort_button(app, "taken_desc")).to_be_enabled()
    expect(app.get_by_role("status")).to_have_count(0)


def test_analyse_from_the_search_by_content_and_search_by_an_image(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, _ = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 2, beach2: 0}))  # city.png not yet
    app.reload()

    search_in(app, "Bildinhalt")
    app.get_by_label("Bildinhalt").fill("blue")
    banner = app.get_by_role("status").filter(has_text="Inhalt „blue“")
    expect(banner).to_contain_text("2 von 3 Bildern analysiert")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    expect(app.locator("main ul > li").first.get_by_role("img", name="beach1.png")).to_be_visible()

    # the missing image is analysed in the background, then found too
    app.get_by_role("button", name="1 fehlende analysieren").click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    expect(banner).not_to_contain_text("analysiert")
    expect(app.get_by_role("button", name=re.compile("fehlende analysieren"))).to_have_count(0)

    # an image as the query: the others ranked by likeness (city.png is grey -> red)
    app.get_by_role("checkbox", name="city.png auswählen").click()
    app.get_by_role("button", name="◈ Ähnlicher Inhalt").click()
    expect(app.get_by_role("status").filter(has_text="Inhalt ähnlich zu city.png")).to_be_visible()
    expect(app.get_by_label("Bildinhalt")).to_have_value("")
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    tiles = app.locator("main ul > li")
    expect(tiles.first.get_by_role("img", name="beach2.png")).to_be_visible()
    expect(app.get_by_role("img", name="city.png")).to_have_count(0)
    expect(sort_button(app, "taken_desc")).to_be_disabled()

    app.get_by_role("button", name="◈ Inhalt wie city.png ✕").click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))
    expect(sort_button(app, "taken_desc")).to_be_enabled()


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
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_tag_suggestions_for_each_image_reviewed_and_given(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    beach1, beach2, city = (media_root / rel for rel in FILES)
    run_async(_set_clip_embeddings(e2e_database, {beach1: 0, beach2: 0, city: 0}))
    app.reload()

    app.get_by_role("checkbox", name="city.png auswählen").click()
    bar = app.get_by_role("region", name="Auswahl")
    bar.get_by_role("button", name="alle geladenen").click()
    open_menu(app, "Bearbeiten")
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
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))


def test_describe_images_by_the_image_model(app: Page) -> None:
    app.get_by_role("checkbox", name="beach1.png auswählen").click()
    open_menu(app, "Bearbeiten")
    bar = app.get_by_role("region", name="Auswahl")
    bar.get_by_role("button", name="✎ Beschreiben (KI)").click()
    dialog = app.get_by_role("dialog", name="Bilder beschreiben")
    expect(dialog).to_contain_text("auf Deutsch")
    dialog.get_by_role("button", name="Beschreiben starten").click()
    expect(dialog).to_be_hidden()
    expect(app.get_by_text("Beschreiben fertig: 1 beschrieben.")).to_be_visible()

    # the loaded image shows its new texts
    open_menu(app, "Bearbeiten")
    bar.get_by_role("button", name="✎ Felder").click()
    fields = app.get_by_role("dialog", name="Felder bearbeiten")
    expect(fields.get_by_label("Titel")).to_have_value("Rot")
    expect(fields.get_by_label("Beschreibung")).to_have_value("Ein rotes Bild.")
    fields.get_by_role("button", name="Abbrechen").click()

    # the texts stay: a second run skips the image
    open_menu(app, "Bearbeiten")
    bar.get_by_role("button", name="✎ Beschreiben (KI)").click()
    dialog.get_by_role("button", name="Beschreiben starten").click()
    expect(app.get_by_text("Beschreiben fertig: 0 beschrieben, 1 übersprungen.")).to_be_visible()


def test_topics_are_made_of_the_chosen_images(
    app: Page, media_root: Path, e2e_database: DatabaseSettings
) -> None:
    run_async(_set_clip_embeddings(e2e_database, {media_root / rel: 0 for rel in FILES}))
    app.reload()
    tag_checkbox(app, "Beach").check()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))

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


def test_one_search_field_and_menus_over_the_images(app: Page) -> None:
    # a text stays in force as a chip when the field goes on to another search
    text = app.get_by_label("Name oder Text enthält")
    text.fill("beach")
    search_in(app, "Prompt")  # at once: what was typed is not lost
    expect(text).to_have_count(0)
    expect(app.get_by_label("Prompt enthält")).to_be_focused()
    expect(count_line(app)).to_have_text(re.compile(r"^2 Bilder"))
    chip = app.get_by_role("button", name="Text „beach“ ✕")
    expect(chip).to_be_visible()
    app.reload()  # the browser remembers the search chosen
    expect(app.get_by_label("Prompt enthält")).to_be_visible()
    chip.click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    # Escape closes the menu only: the selection stays, a typed bound is applied
    app.get_by_role("checkbox", name="city.png auswählen").click()
    menu = filter_menu(app, "Datei")
    menu.get_by_label("Dateigröße von").fill("1")
    app.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    expect(app.get_by_role("button", name="Größe ≥ 1 MB ✕")).to_be_visible()
    expect(app.get_by_role("button", name=re.compile(r"^Datei\s*1"))).to_be_visible()
    app.get_by_role("button", name="Größe ≥ 1 MB ✕").click()
    expect(count_line(app)).to_have_text(re.compile(r"^3 Bilder"))

    # only one menu is open at a time, and it stays inside a small window
    app.set_viewport_size({"width": 400, "height": 800})
    menu = filter_menu(app, "Datei")
    filter_menu(app, "Prompt")
    expect(menu).to_have_count(0)
    for name in ("Prompt", "Datei"):
        box = filter_menu(app, name).bounding_box()
        assert box is not None and box["x"] >= 0 and box["x"] + box["width"] <= 400
    app.get_by_label("Datum bis").click()  # the tiles do not cover the menu


def test_tiles_show_the_orientation(app: Page) -> None:
    tile = app.locator("figure").filter(has=app.get_by_role("img", name="city.png"))
    expect(tile.get_by_title(re.compile("^Querformat · 120 × 80"))).to_be_visible()
