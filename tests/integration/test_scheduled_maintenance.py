"""Scheduled database maintenance per catalog: schedule, runs of any catalog, job overview.

Databases: the default catalog ``yamm_mt_test`` and its siblings ``yamm_mt_test_*_test``,
all dropped afterwards.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.db import recreate_database, run_async, with_database
from yamm.apps.thumbnail_viewer import maintenance_api
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalogs import CatalogSettings
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import analyze_database

DEFAULT_DB = "yamm_mt_test"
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


@pytest.fixture
async def client(
    catalogs: CatalogSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx2.AsyncClient]:
    app = create_app(
        ThumbnailViewerSettings(
            database=catalogs.settings_for(catalogs.active()),
            catalogs=catalogs,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            maintenance=True,
        )
    )

    # the tests call the scheduler's check themselves
    async def idle(_state: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(maintenance_api, "run_scheduler", idle)
    async with app.router.lifespan_context(app):
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
            c.state = app.state.yamm  # type: ignore[attr-defined]
            yield c


def _catalog(body: dict, database: str) -> dict:
    return next(c for c in body["catalogs"] if c["database"] == database)


async def _wait_idle(client: httpx2.AsyncClient) -> None:
    await client.state.maintenance_jobs.wait_idle()  # type: ignore[attr-defined]


async def test_each_catalog_has_its_own_schedule_and_runs_while_another_is_in_use(
    client: httpx2.AsyncClient,
) -> None:
    created = await client.post("/api/catalogs", json={"name": "Privat"})
    assert created.status_code == 201
    privat = _catalog(created.json(), PRIVAT_DB)
    assert (privat["maintenance_days"], privat["maintenance_hour"]) == (7, 3)
    assert privat["maintenance_at"] is None

    changed = await client.patch(
        f"/api/catalogs/{PRIVAT_DB}", json={"maintenance_days": 3, "maintenance_hour": 0}
    )
    privat = _catalog(changed.json(), PRIVAT_DB)
    assert (privat["maintenance_days"], privat["maintenance_hour"]) == (3, 0)
    assert privat["maintenance_next"] is not None
    bad = await client.patch(f"/api/catalogs/{PRIVAT_DB}", json={"maintenance_hour": 24})
    assert bad.status_code == 422
    # the default catalog only on demand
    await client.patch(f"/api/catalogs/{DEFAULT_DB}", json={"maintenance_days": 0})

    # the schedule takes the catalog that is due, though another one is in use
    jobs = await maintenance_api.check_schedules(client.state)  # type: ignore[attr-defined]
    assert [j.params["database"] for j in jobs] == [PRIVAT_DB]
    overview = (await client.get("/api/jobs")).json()
    listed = overview["active"] + overview["finished"]
    assert any(j["queue"] == "Wartung" and j["kind"] == "db_maintenance" for j in listed)
    await _wait_idle(client)
    assert jobs[0].status == "done", jobs[0].error

    body = (await client.get("/api/catalogs")).json()
    privat = _catalog(body, PRIVAT_DB)
    assert privat["maintenance_at"] is not None
    assert privat["maintenance_result"]["tables"] > 10
    assert _catalog(body, DEFAULT_DB)["maintenance_next"] is None
    # maintained just now: not due again
    assert await maintenance_api.check_schedules(client.state) == []  # type: ignore[attr-defined]


async def test_maintenance_on_demand_and_on_the_status_page(client: httpx2.AsyncClient) -> None:
    started = await client.post(f"/api/maintenance/{DEFAULT_DB}")
    assert started.status_code == 202
    again = await client.post(f"/api/maintenance/{DEFAULT_DB}")
    assert again.json()["id"] == started.json()["id"]  # one run per catalog at a time
    await _wait_idle(client)
    assert (await client.get("/api/catalogs")).json()["active"]["maintenance_at"] is not None
    checks = {c["key"]: c for c in (await client.get("/api/status")).json()["checks"]}
    assert checks["maintenance"]["level"] == "ok"
    assert checks["maintenance"]["detail"].startswith("Zuletzt vor 0 h")

    missing = await client.post("/api/maintenance/yamm_mt_test_nope_test")
    assert missing.status_code == 404


async def test_lost_statistics_of_any_catalog_are_restored_at_the_start(
    client: httpx2.AsyncClient, catalogs: CatalogSettings
) -> None:
    await client.post("/api/catalogs", json={"name": "Privat"})
    for database in (DEFAULT_DB, PRIVAT_DB):
        engine = create_engine(catalogs.settings_for(database))
        try:
            await analyze_database(engine)
            if database == PRIVAT_DB:  # only this one crashed
                async with engine.connect() as conn:
                    await conn.execute(text("SELECT pg_stat_reset()"))
                    await conn.commit()
        finally:
            await engine.dispose()
    state = client.state  # type: ignore[attr-defined]
    assert await maintenance_api.restore_all_statistics(state) == [PRIVAT_DB]
    assert await maintenance_api.restore_all_statistics(state) == []
