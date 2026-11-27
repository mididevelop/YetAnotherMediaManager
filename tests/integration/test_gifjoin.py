"""Joining GIF snippets in the catalog: proposal, job, new catalog image, locked cases."""

import asyncio
import io
import random
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from ..gifs import cut_gifs, moving_frames, write_gif
from .catalog_data import clear_catalog


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    folder = root / "clips"
    folder.mkdir(parents=True)
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            gifjoin=True,
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.folder = folder  # type: ignore[attr-defined]
        c.out = tmp_path / "up"  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.jobs.wait_idle()
    await app.state.yamm.gifjoin_jobs.wait_idle()
    await app.state.yamm.context.engine.dispose()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _import(client: httpx2.AsyncClient) -> dict[str, dict]:
    folder = str(client.folder)  # type: ignore[attr-defined]
    job = await client.post("/api/catalog/import/folder", json={"folder": folder})
    await _wait(client, job.json())
    # the maintenance job queued after the import shares the test's session: let it end
    await client.state.jobs.wait_idle()  # type: ignore[attr-defined]
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return {i["filename"]: i for i in page["images"]}


async def _merged(client: httpx2.AsyncClient, ids: list[int], **extra: object) -> dict:
    started = await client.post("/api/catalog/gifjoin", json={"image_ids": ids, **extra})
    assert started.status_code == 202, started.text
    job = started.json()
    for _ in range(500):
        job = (await client.get(f"/api/catalog/gifjoin/{job['id']}")).json()
        if job["status"] in {"done", "failed", "cancelled"}:
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("join did not finish")


async def _snippets(client: httpx2.AsyncClient) -> tuple[list[Path], dict[str, dict]]:
    folder: Path = client.folder  # type: ignore[attr-defined]
    paths = cut_gifs(folder, [15, 30, 45])
    return paths, await _import(client)


async def test_propose_puts_shuffled_snippets_in_order(client: httpx2.AsyncClient) -> None:
    paths, images = await _snippets(client)
    shuffled = random.Random(3).sample(paths, len(paths))
    ids = [images[p.name]["id"] for p in shuffled]
    response = await client.post("/api/catalog/gifjoin/propose", json={"image_ids": ids})
    assert response.status_code == 200, response.text
    proposal = response.json()
    assert [p["filename"] for p in proposal["pieces"]] == [p.name for p in paths]
    assert all(
        p["frames"] == 15 and (p["width"], p["height"]) == (96, 64) for p in proposal["pieces"]
    )
    assert len(proposal["seams"]) == 3 and all(s["sure"] for s in proposal["seams"])


async def test_merge_makes_a_new_image_with_the_data_of_the_first(
    client: httpx2.AsyncClient,
) -> None:
    paths, images = await _snippets(client)
    first = images[paths[0].name]["id"]
    await client.post("/api/catalog/tagging", json={"image_ids": [first], "add": ["Clip|Teil"]})
    await client.patch(
        "/api/catalog/images", json={"image_ids": [first], "rating": 4, "title": "T"}
    )
    job = await _merged(client, [images[p.name]["id"] for p in paths])
    assert job["status"] == "done" and job["filename"] == "part0_merged.gif"
    folder: Path = client.folder  # type: ignore[attr-defined]
    target = folder / "part0_merged.gif"
    with Image.open(target) as merged:
        assert merged.n_frames == 60
    assert all(p.exists() for p in paths)  # the snippets stay
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    new = next(i for i in page["images"] if i["id"] == job["image_id"])
    assert (new["filename"], new["rating"], new["title"]) == ("part0_merged.gif", 4, "T")
    assert "Clip|Teil" in new["tags"] and (new["width"], new["height"]) == (96, 64)
    assert len(page["images"]) == 5


async def test_a_second_join_does_not_overwrite_the_first(client: httpx2.AsyncClient) -> None:
    paths, images = await _snippets(client)
    ids = [images[p.name]["id"] for p in paths[:2]]
    first = await _merged(client, ids)
    second = await _merged(client, ids)
    assert (first["filename"], second["filename"]) == ("part0_merged.gif", "part0_merged2.gif")


async def test_the_name_can_be_chosen(client: httpx2.AsyncClient) -> None:
    paths, images = await _snippets(client)
    job = await _merged(client, [images[p.name]["id"] for p in paths[:2]], name="komplett")
    assert job["filename"] == "komplett.gif"
    bad = await client.post(
        "/api/catalog/gifjoin",
        json={"image_ids": [images[p.name]["id"] for p in paths[:2]], "name": "../x"},
    )
    assert bad.status_code == 422


async def test_file_protection_writes_to_the_output_folder(client: httpx2.AsyncClient) -> None:
    paths, images = await _snippets(client)
    client.state.context.catalog = replace(  # type: ignore[attr-defined]
        client.state.context.catalog,  # type: ignore[attr-defined]
        protect_files=True,
    )
    job = await _merged(client, [images[p.name]["id"] for p in paths[:2]])
    assert job["status"] == "done"
    assert [p.name for p in client.out.iterdir()] == ["part0_merged.gif"]  # type: ignore[attr-defined]
    assert not (client.folder / "part0_merged.gif").exists()  # type: ignore[attr-defined]


async def test_unsuitable_selections_are_refused(client: httpx2.AsyncClient) -> None:
    folder: Path = client.folder  # type: ignore[attr-defined]
    paths = cut_gifs(folder, [30])
    write_gif(folder / "big.gif", moving_frames(10, (128, 96)))
    Image.new("RGB", (96, 64)).save(folder / "still.gif")
    Image.new("RGB", (96, 64)).save(folder / "photo.png")
    images = await _import(client)

    async def propose(*names: str) -> httpx2.Response:
        ids = [images[n]["id"] for n in names]
        return await client.post("/api/catalog/gifjoin/propose", json={"image_ids": ids})

    response = await propose(paths[0].name, "big.gif")
    assert response.status_code == 422 and "big.gif 128×96" in response.json()["detail"]
    response = await propose(paths[0].name, "still.gif")
    assert response.status_code == 422 and "nicht animiert" in response.json()["detail"]
    response = await propose(paths[0].name, "photo.png")
    assert response.status_code == 422 and "photo.png" in response.json()["detail"]
    assert (await propose(paths[0].name)).status_code == 422  # one is not enough
    unknown = await client.post("/api/catalog/gifjoin/propose", json={"image_ids": [1, 999_999]})
    assert unknown.status_code == 404
    twice = await client.post(
        "/api/catalog/gifjoin", json={"image_ids": [images["big.gif"]["id"]] * 2}
    )
    assert twice.status_code == 422


async def test_first_and_last_frame_are_served(client: httpx2.AsyncClient) -> None:
    paths, images = await _snippets(client)
    image_id = images[paths[0].name]["id"]
    url = f"/api/catalog/gifjoin/{image_id}/frame"
    first = await client.get(url, params={"which": "first", "size": 64})
    last = await client.get(url, params={"which": "last", "size": 64})
    assert first.status_code == last.status_code == 200
    assert first.headers["content-type"] == "image/webp" and first.content != last.content
    with Image.open(io.BytesIO(first.content)) as small:
        assert max(small.size) == 64
    assert (await client.get(url, params={"which": "middle"})).status_code == 422
    assert (await client.get("/api/catalog/gifjoin/999999/frame")).status_code == 404


def test_gifjoin_is_off_unless_the_config_enables_it() -> None:
    assert ThumbnailViewerSettings.from_config({}).gifjoin is False
    assert ThumbnailViewerSettings.from_config({"GifJoin": {"Enabled": True}}).gifjoin is True


async def test_switched_off_the_endpoints_answer_404(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/catalog/gifjoin/status")).json() == {"enabled": True}
    client.state.settings = replace(client.state.settings, gifjoin=False)  # type: ignore[attr-defined]
    assert (await client.get("/api/catalog/gifjoin/status")).json() == {"enabled": False}
    response = await client.post("/api/catalog/gifjoin/propose", json={"image_ids": [1, 2]})
    assert response.status_code == 404


async def test_not_offered_by_a_photo_catalog(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.context.catalog, kind=CatalogKind.PHOTO)
    assert (await client.get("/api/catalog/gifjoin/status")).json() == {"enabled": False}
    response = await client.post("/api/catalog/gifjoin/propose", json={"image_ids": [1, 2]})
    assert response.status_code == 403 and "does not offer gifjoin" in response.text
