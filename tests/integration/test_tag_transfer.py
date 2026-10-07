"""Copying tag trees between catalogs: service, API and ``yamm-catalog tags``.

Databases: the default catalog ``yamm_tt_test`` (source) and ``yamm_tt_test_*_test``,
all dropped afterwards.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import make_url, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.db import recreate_database, run_async, with_database
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImageTag, CatalogTag
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tag_transfer import (
    preview_between,
    transfer_between,
    with_subtrees,
)
from yamm.apps.thumbnail_viewer.tagging import assign_tags, ensure_tags
from yamm.apps.upscaler import UpscalerSettings
from yamm.catalog_cli import main as catalog_main
from yamm.shared.catalogs import CatalogError, CatalogManager, CatalogSettings
from yamm.shared.database import DatabaseSettings, create_engine

from .catalog_data import load_catalog
from .test_catalog import _img

DEFAULT_DB = "yamm_tt_test"
PRIVAT_DB = f"{DEFAULT_DB}_privat_test"


async def _drop_siblings(url: str) -> None:
    admin = create_async_engine(
        make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as conn:
            names = (
                await conn.execute(
                    text("SELECT datname FROM pg_database WHERE datname LIKE :p"),
                    {"p": f"{DEFAULT_DB}\\_%\\_test"},
                )
            ).scalars()
            for name in list(names):
                await conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()


async def _in(db: DatabaseSettings, work: object) -> object:
    engine = create_engine(db)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            result = await work(session)  # type: ignore[operator]
            await session.commit()
            return result
    finally:
        await engine.dispose()


async def _fill_source(session: AsyncSession) -> None:
    await load_catalog(session, DarktableData([_img(1, "/pics")], [], []))
    image_id = await session.scalar(text("SELECT id FROM catalog_images"))
    await assign_tags(session, [image_id], ["Orte|Deutschland|Berlin", "Personen|Anna"])
    await ensure_tags(session, ["Orte|Frankreich"])
    await session.execute(
        update(CatalogTag)
        .where(CatalogTag.path == "Orte|Deutschland|Berlin")
        .values(synonyms=["Hauptstadt"])
    )
    session.add(CatalogTag(path="darktable|format|jpg", name="jpg", depth=2, synonyms=[]))


@pytest.fixture
def catalogs(test_database: DatabaseSettings, tmp_path: Path) -> Iterator[CatalogSettings]:
    """Source "Standard" with tags, target "Privat" with ``orte`` and ``Eigen``."""
    url = with_database(test_database.url, DEFAULT_DB)
    run_async(_drop_siblings(url))
    base = run_async(recreate_database(url))
    settings = CatalogSettings(base, state_file=tmp_path / "catalog.json", suffix="_test")
    run_async(_in(base, _fill_source))
    run_async(CatalogManager(settings).create("Privat"))
    run_async(_in(settings.settings_for(PRIVAT_DB), lambda s: ensure_tags(s, ["orte", "Eigen"])))
    yield settings
    run_async(_drop_siblings(url))


async def _tags(db: DatabaseSettings) -> dict[str, tuple[str | None, list[str]]]:
    """Return path -> (parent path, synonyms) of a catalog."""

    async def read(session: AsyncSession) -> dict[str, tuple[str | None, list[str]]]:
        tags = list(await session.scalars(select(CatalogTag)))
        by_id = {t.id: t.path for t in tags}
        return {t.path: (by_id.get(t.parent_id or 0), list(t.synonyms)) for t in tags}

    return await _in(db, read)  # type: ignore[return-value]


async def test_preview_and_transfer(catalogs: CatalogSettings) -> None:
    manager = CatalogManager(catalogs)
    preview = await preview_between(manager, "Standard", "Privat")
    assert [(p.tag.path, p.tag.images, p.exists) for p in preview] == [
        ("Orte", 0, True),  # the target has "orte"
        ("Orte|Deutschland", 0, False),
        ("Orte|Deutschland|Berlin", 1, False),
        ("Orte|Frankreich", 0, False),
        ("Personen", 0, False),
        ("Personen|Anna", 1, False),
    ]  # darktable|… is never offered

    # "Personen" with its sub-tags left out; "Orte|Deutschland" alone (structure only)
    skip = with_subtrees((p.tag for p in preview), ["personen"]) | {"Orte|Deutschland"}
    result = await transfer_between(manager, "Standard", PRIVAT_DB, skip)
    assert sorted(result.created) == [
        "orte|Deutschland",
        "orte|Deutschland|Berlin",
        "orte|Frankreich",
    ]  # joined the target's "orte", which keeps its spelling
    assert (result.existing, result.excluded) == (1, 3)

    tags = await _tags(catalogs.settings_for(PRIVAT_DB))
    assert tags == {
        "orte": (None, []),
        "Eigen": (None, []),
        "orte|Deutschland": ("orte", []),  # excluded: plain level, no synonyms
        "orte|Deutschland|Berlin": ("orte|Deutschland", ["Hauptstadt"]),
        "orte|Frankreich": ("orte", []),
    }

    async def assignments(session: AsyncSession) -> int:
        return len(list(await session.scalars(select(CatalogImageTag.tag_id))))

    assert await _in(catalogs.settings_for(PRIVAT_DB), assignments) == 0  # tags only

    again = await transfer_between(manager, "Standard", "Privat", skip)
    assert again.created == [] and again.existing == 3  # the kept ones
    with pytest.raises(CatalogError, match="same catalog"):
        await transfer_between(manager, "Privat", PRIVAT_DB)


@pytest.fixture
async def client(catalogs: CatalogSettings, tmp_path: Path) -> AsyncIterator[httpx2.AsyncClient]:
    app = create_app(
        ThumbnailViewerSettings(
            database=catalogs.settings_for(DEFAULT_DB),
            catalogs=catalogs,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
            yield c


async def test_api(client: httpx2.AsyncClient, catalogs: CatalogSettings) -> None:
    preview = await client.get(f"/api/catalogs/{PRIVAT_DB}/tags-from/{DEFAULT_DB}")
    assert preview.status_code == 200, preview.text
    berlin = next(t for t in preview.json() if t["path"] == "Orte|Deutschland|Berlin")
    assert berlin == {
        "path": "Orte|Deutschland|Berlin",
        "name": "Berlin",
        "depth": 2,
        "images": 1,
        "exists": False,
    }
    done = await client.post(
        f"/api/catalogs/{PRIVAT_DB}/tags-from/{DEFAULT_DB}",
        json={"exclude": ["Personen", "Personen|Anna"]},
    )
    assert done.json() == {
        "created": ["orte|Deutschland", "orte|Frankreich", "orte|Deutschland|Berlin"],
        "existing": 1,
        "excluded": 2,
    }
    missing = await client.get(f"/api/catalogs/{PRIVAT_DB}/tags-from/yamm_nope_test")
    assert missing.status_code == 404

    created = await client.post(
        "/api/catalogs",
        json={"name": "Arbeit", "tags_from": DEFAULT_DB, "tags_exclude": ["Orte|Frankreich"]},
    )
    assert created.status_code == 201, created.text
    arbeit = await _tags(catalogs.settings_for(f"{DEFAULT_DB}_arbeit_test"))
    assert "Personen|Anna" in arbeit and "Orte|Frankreich" not in arbeit


def test_command_line(
    catalogs: CatalogSettings, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    conf = tmp_path / "yamm.conf"
    conf.write_text(
        f"<Database>\n    Url {catalogs.base.url}\n    CatalogSuffix _test\n"
        f"    CatalogStateFile {catalogs.state_file}\n</Database>\n"
    )
    catalog_main(["-c", str(conf), "tags", "Standard", "Privat", "--skip-tag", "orte", "--dry-run"])
    out = capsys.readouterr().out
    assert "skip  Orte|Deutschland|Berlin" in out and "new   Personen|Anna  (1 images" in out
    assert "orte|Frankreich" not in run_async(_tags(catalogs.settings_for(PRIVAT_DB)))

    catalog_main(["-c", str(conf), "tags", "Standard", "Privat", "--skip-tag", "Orte"])
    assert "2 tags created, 0 existed already, 4 left out" in capsys.readouterr().out
    catalog_main(["-c", str(conf), "create", "Test", "--tags-from", "Standard"])
    test_tags = run_async(_tags(catalogs.settings_for(f"{DEFAULT_DB}_test_test")))
    assert len(test_tags) == 6
