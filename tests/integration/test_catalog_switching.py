"""The server and its catalogs: ``/api/catalogs``, switching, file protection.

Databases: the default catalog ``yamm_sw_test`` and its siblings ``yamm_sw_test_*_test``,
all dropped afterwards.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.db import recreate_database, run_async, with_database
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalogs import CatalogSettings
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import InstanceLock

DEFAULT_DB = "yamm_sw_test"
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


@pytest.fixture
def catalogs(test_database: DatabaseSettings, tmp_path: Path) -> Iterator[CatalogSettings]:
    url = with_database(test_database.url, DEFAULT_DB)
    run_async(_drop_siblings(url))
    base = run_async(recreate_database(url))
    yield CatalogSettings(base, state_file=tmp_path / "catalog.json", suffix="_test")
    run_async(_drop_siblings(url))


def _app(catalogs: CatalogSettings, tmp_path: Path, database: str | None = None) -> FastAPI:
    return create_app(
        ThumbnailViewerSettings(
            database=catalogs.settings_for(database or catalogs.active()),
            catalogs=catalogs,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )


@pytest.fixture
async def client(catalogs: CatalogSettings, tmp_path: Path) -> AsyncIterator[httpx2.AsyncClient]:
    app = _app(catalogs, tmp_path)
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
            c.app = app  # type: ignore[attr-defined]
            yield c


def _names(body: dict) -> list[str]:
    return [c["name"] for c in body["catalogs"]]


async def test_create_switch_protect_delete(
    client: httpx2.AsyncClient, catalogs: CatalogSettings
) -> None:
    listed = await client.get("/api/catalogs")
    body = listed.json()
    assert listed.headers["X-YAMM-Catalog"] == DEFAULT_DB
    assert body["active"]["name"] == "Standard" and body["manageable"] is True
    assert _names(body) == ["Standard"]

    created = await client.post("/api/catalogs", json={"name": "Privat", "protect_files": True})
    assert created.status_code == 201, created.text
    assert _names(created.json()) == ["Standard", "Privat"]
    assert created.json()["active"]["database"] == DEFAULT_DB  # not switched
    dup = await client.post("/api/catalogs", json={"name": "privat"})
    assert dup.status_code == 422 and "exists already" in dup.json()["detail"]

    made = await client.post("/api/catalog/collections", json={"name": "Urlaub", "filter": {}})
    assert made.status_code == 201, made.text

    switched = await client.post("/api/catalogs/switch", json={"database": PRIVAT_DB})
    assert switched.status_code == 200, switched.text
    assert switched.json()["active"]["name"] == "Privat"
    assert switched.headers["X-YAMM-Catalog"] == PRIVAT_DB
    assert catalogs.active() == PRIVAT_DB  # remembered for the next start
    assert (await client.get("/api/catalog/collections")).json() == []  # another database

    # file protection: no deleting into the trash, no XMP export
    for path, payload in (
        ("/api/catalog/images/delete/preview", {"image_ids": [1]}),
        ("/api/catalog/images/delete", {"image_ids": [1]}),
        ("/api/catalog/export/xmp", {"image_ids": [1]}),
    ):
        refused = await client.post(path, json=payload)
        assert refused.status_code == 403 and "protects its files" in refused.json()["detail"]
    changed = await client.patch(f"/api/catalogs/{PRIVAT_DB}", json={"protect_files": False})
    assert changed.json()["active"]["protect_files"] is False
    allowed = await client.post("/api/catalog/images/delete/preview", json={"image_ids": [1]})
    assert allowed.status_code == 200

    # hidden folders of the folder view: per catalog, normalised
    hidden = await client.patch(
        f"/api/catalogs/{PRIVAT_DB}", json={"hidden_dirs": ["/mnt/e/archiv/", "/mnt/d"]}
    )
    assert hidden.json()["active"]["hidden_dirs"] == ["/mnt/d", "/mnt/e/archiv"]
    others = [c for c in hidden.json()["catalogs"] if c["database"] != PRIVAT_DB]
    assert all(c["hidden_dirs"] == [] for c in others)
    bad = await client.patch(f"/api/catalogs/{PRIVAT_DB}", json={"hidden_dirs": ["rel"]})
    assert bad.status_code == 422
    variants = await client.patch(
        f"/api/catalogs/{PRIVAT_DB}", json={"variant_dirs": ["/mnt/d/serien/"]}
    )
    assert variants.json()["active"]["variant_dirs"] == ["/mnt/d/serien"]
    assert variants.json()["active"]["hidden_dirs"] == ["/mnt/d", "/mnt/e/archiv"]

    # catalog type: mixed by default (every feature), photo has no prompts
    assert hidden.json()["active"]["kind"] == "mixed"
    assert "prompts" in hidden.json()["active"]["features"]
    photo = await client.patch(f"/api/catalogs/{PRIVAT_DB}", json={"kind": "photo"})
    assert photo.json()["active"]["kind"] == "photo"
    assert photo.json()["active"]["features"] == ["exif_filters", "gps", "raw"]
    bad = await client.patch(f"/api/catalogs/{PRIVAT_DB}", json={"kind": "foo"})
    assert bad.status_code == 422
    counted = await client.get(f"/api/catalogs/{PRIVAT_DB}/prompts")
    assert counted.json() == {"prompts": 0}
    assert (await client.get("/api/catalogs/yamm_nowhere/prompts")).status_code == 404

    gone = await client.delete(f"/api/catalogs/{PRIVAT_DB}", params={"backup": "false"})
    assert gone.status_code == 409 and "switch to another catalog" in gone.json()["detail"]
    back = await client.post("/api/catalogs/switch", json={"database": DEFAULT_DB})
    assert back.json()["active"]["default"] is True
    assert [c["name"] for c in (await client.get("/api/catalog/collections")).json()] == ["Urlaub"]
    standard = await client.delete(f"/api/catalogs/{DEFAULT_DB}", params={"backup": "false"})
    assert standard.status_code == 409
    gone = await client.delete(f"/api/catalogs/{PRIVAT_DB}", params={"backup": "false"})
    assert gone.status_code == 200 and _names(gone.json()) == ["Standard"]

    unknown = await client.post("/api/catalogs/switch", json={"database": "yamm_nope_test"})
    assert unknown.status_code == 404


async def test_switch_is_refused_while_jobs_run_or_the_catalog_is_in_use(
    client: httpx2.AsyncClient, catalogs: CatalogSettings
) -> None:
    await client.post("/api/catalogs", json={"name": "Privat"})

    release = asyncio.Event()

    async def slow() -> dict[str, object]:
        await release.wait()
        return {}

    state = client.app.state.yamm  # type: ignore[attr-defined]
    state.jobs.submit("test", {}, slow)
    busy = await client.post("/api/catalogs/switch", json={"database": PRIVAT_DB})
    assert busy.status_code == 409 and "jobs still running (test)" in busy.json()["detail"]
    release.set()
    await state.jobs.wait_idle()

    # another server holds the catalog: the switch fails, the old catalog stays in use
    engine = create_engine(catalogs.settings_for(PRIVAT_DB))
    lock = InstanceLock(engine)
    await lock.acquire()
    try:
        locked = await client.post("/api/catalogs/switch", json={"database": PRIVAT_DB})
        assert locked.status_code == 409 and "already used by" in locked.json()["detail"]
        deleting = await client.delete(f"/api/catalogs/{PRIVAT_DB}", params={"backup": "false"})
        assert deleting.status_code == 409 and "in use by" in deleting.json()["detail"]
    finally:
        await lock.release()
        await engine.dispose()
    assert (await client.get("/api/catalogs")).json()["active"]["database"] == DEFAULT_DB
    assert (await client.get("/api/catalog/collections")).status_code == 200  # still works


async def test_start_falls_back_when_the_catalog_in_use_is_gone(
    catalogs: CatalogSettings, tmp_path: Path
) -> None:
    catalogs.set_active(f"{DEFAULT_DB}_deleted_test")
    app = _app(catalogs, tmp_path)
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
            body = (await c.get("/api/catalogs")).json()
    assert body["active"]["database"] == DEFAULT_DB
    assert catalogs.active() == DEFAULT_DB


async def test_apps_without_catalog_settings_show_only_their_database(
    test_database: DatabaseSettings, tmp_path: Path
) -> None:
    app = create_app(
        ThumbnailViewerSettings(
            database=test_database,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
            body = (await c.get("/api/catalogs")).json()
            created = await c.post("/api/catalogs", json={"name": "X"})
    assert body["manageable"] is False and _names(body) == ["Standard"]
    assert created.status_code == 409
