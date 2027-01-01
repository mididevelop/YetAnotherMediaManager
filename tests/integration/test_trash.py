"""Emptying the trash folder: the API, the schedule and what must stay."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer import trash_api
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.trash import TrashSettings

from .catalog_data import load_catalog
from .test_catalog import _img


def _day(age: int) -> str:
    return (date.today() - timedelta(days=age)).isoformat()


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await load_catalog(session, DarktableData([_img(1, "/pics")], [], []))
    trash = tmp_path / "trash"
    for age in (45, 31, 30, 0):
        file = trash / _day(age) / "home" / "a.jpg"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"x" * 100)
    (trash / "keep").mkdir()
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            trash_dir=trash,
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            trash=TrashSettings(state_file=tmp_path / "trash.json"),
        )
    )

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    state = app.state.yamm
    state.session_factory = factory
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.state = state  # type: ignore[attr-defined]
        c.trash = trash  # type: ignore[attr-defined]
        yield c
    await state.maintenance_jobs.wait_idle()
    await state.context.engine.dispose()


def _left(client: httpx2.AsyncClient) -> set[str]:
    return {p.name for p in client.trash.iterdir()}  # type: ignore[attr-defined]


async def test_listing_and_emptying(client: httpx2.AsyncClient) -> None:
    state = (await client.get("/api/trash")).json()
    assert [(d["name"], d["age"], d["files"], d["size"]) for d in state["days"]] == [
        (_day(age), age, 1, 100) for age in (45, 31, 30, 0)
    ]
    assert state["options"] == {"auto": False, "keep_days": 30}
    assert (state["persisted"], state["blocked"], state["job"]) == (True, None, None)

    started = await client.post("/api/trash/empty", json={"folders": [_day(45), _day(0)]})
    assert started.status_code == 202, started.text
    await client.state.maintenance_jobs.wait_idle()  # type: ignore[attr-defined]
    assert _left(client) == {_day(31), _day(30), "keep"}
    job = (await client.get("/api/trash")).json()["job"]
    assert (job["status"], job["result"]["files"], job["result"]["freed"]) == ("done", 2, 200)
    listed = (await client.get("/api/jobs")).json()["finished"][0]
    assert (listed["kind"], listed["queue"], listed["done"], listed["total"]) == (
        "trash_empty",
        "Wartung",
        2,
        2,
    )


async def test_only_day_folders_can_be_named(client: httpx2.AsyncClient) -> None:
    for name in ("keep", "..", f"../trash/{_day(45)}", f"{_day(45)}/home", "/"):
        refused = await client.post("/api/trash/empty", json={"folders": [name]})
        assert refused.status_code == 422, name
    assert (await client.post("/api/trash/empty", json={"folders": []})).status_code == 422
    assert len(_left(client)) == 5


async def test_the_schedule_deletes_only_when_switched_on(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    assert await trash_api.check_schedule(state) is None  # off by default
    for bad in (0, -1, 99999):
        answer = await client.put("/api/trash/options", json={"auto": True, "keep_days": bad})
        assert answer.status_code == 422
    saved = await client.put("/api/trash/options", json={"auto": True, "keep_days": 30})
    assert saved.json()["options"] == {"auto": True, "keep_days": 30}

    job = await trash_api.check_schedule(state)
    assert job is not None
    await state.maintenance_jobs.wait_idle()
    assert _left(client) == {_day(30), _day(0), "keep"}  # 30 days old: one more day
    # once a day at most
    (client.trash / _day(50)).mkdir()  # type: ignore[attr-defined]
    assert await trash_api.check_schedule(state) is None
    checks = (await client.get("/api/status")).json()["checks"]
    detail = next(c["detail"] for c in checks if c["key"] == "trash")
    assert "nach 30 Tagen endgültig gelöscht" in detail


async def test_what_must_stay(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    trash: Path = client.trash  # type: ignore[attr-defined]
    await session.execute(
        update(CatalogImage).values(path=str(trash / _day(45) / "home" / "a.jpg"))
    )
    await session.flush()
    await client.post("/api/trash/empty", json={"folders": [_day(45), _day(31)]})
    state = client.state  # type: ignore[attr-defined]
    await state.maintenance_jobs.wait_idle()
    assert _left(client) == {_day(45), _day(30), _day(0), "keep"}
    result = (await client.get("/api/trash")).json()["job"]["result"]
    assert result["folders"] == [_day(31)] and "Katalogbilder" in result["errors"][0]


async def test_nothing_is_deleted_in_a_media_folder(
    client: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trash_api, "unsafe_reason", lambda *_: "Medienordner im Papierkorb")
    assert (await client.get("/api/trash")).json()["blocked"] == "Medienordner im Papierkorb"
    refused = await client.post("/api/trash/empty", json={"folders": [_day(45)]})
    assert refused.status_code == 409
    # the schedule's job is refused as well
    state = client.state  # type: ignore[attr-defined]
    job = trash_api.submit_empty(state, [_day(45)])
    await state.maintenance_jobs.wait_idle()
    assert job.status == "failed" and _day(45) in _left(client)
